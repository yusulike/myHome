# -*- coding: utf-8 -*-
"""CoupangPlay MINI Kodi UI 라우터 및 재생 컨트롤러."""

import json
import os
import sys
import time
import urllib.parse

import inputstreamhelper
import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from coupangCore import COOKIES_DEFAULT, Coupang

__addon__ = xbmcaddon.Addon()
__language__ = __addon__.getLocalizedString
__profile__ = xbmcvfs.translatePath(__addon__.getAddonInfo("profile"))
__version__ = __addon__.getAddonInfo("version")
__addonid__ = __addon__.getAddonInfo("id")
__addonname__ = __addon__.getAddonInfo("name")

SEARCHED_FILE_NAME = xbmcvfs.translatePath(os.path.join(__profile__, "coupang_searched.txt"))

MAIN_GROUP = [
    {"title": "이번 주 TOP 20", "mode": "TOP20"},
    {"title": "오직 쿠팡플레이에서", "mode": "CATEGORY_LIST", "vType": "ORIGINAL", "collectionId": "525c9e79-aa9c-448f-a22d-431db00780bd"},
    {"title": "홈   (장르별)", "mode": "CATEGORY_GROUPLIST", "vType": "ALL"},
    {"title": "TV   (장르별)", "mode": "CATEGORY_GROUPLIST", "vType": "TVSHOWS"},
    {"title": "영화 (장르별)", "mode": "CATEGORY_GROUPLIST", "vType": "MOVIES"},
    {"title": "(패스) 스포츠", "mode": "SPORTS_MAINLIST_LEAGUE"},
    {"title": "(패스) Paramount+", "mode": "PASS_GROUPLIST", "collectionId": "1afeaf87-0b7a-4a49-a971-fa5be7aedf4e"},
    {"title": "(패스) Sony Pictures", "mode": "PASS_GROUPLIST", "collectionId": "5b37af01-01fb-4361-ba5b-0f23f307d557"},
    {"title": "TV   (테마별)", "mode": "THEME_GROUPLIST", "vType": "TVSHOWS"},
    {"title": "영화 (테마별)", "mode": "THEME_GROUPLIST", "vType": "MOVIES"},
    {"title": "-----------------", "mode": "XXX"},
    {"title": "Watched (시청목록)", "mode": "WATCH", "icon": "history.png"},
    {"title": "(쿠팡) 검색", "mode": "LOCAL_SEARCH", "icon": "search.png"},
    {"title": "(쿠팡) 검색기록", "mode": "SEARCH_HISTORY", "icon": "search_history.png"},
    {"title": "통합검색(웨이브,티빙,왓챠,쿠팡,넷플)", "mode": "TOTAL_SEARCH", "icon": "search.png"},
    {"title": "통합검색(웨이브,티빙,왓챠,쿠팡,넷플) 기록", "mode": "TOTAL_HISTORY", "icon": "search_history.png"},
    {"title": "통합 찜 목록 (bookmark mini)", "mode": "MENU_BOOKMARK", "icon": "bookmark.png"},
]

WATCH_GROUP = [
    {"title": "시리즈 시청내역", "mode": "WATCH", "stype": "tvshow"},
    {"title": "영화 시청내역", "mode": "WATCH", "stype": "movie"},
]

INFO_CONVERT_KEY = {
    "title": {"func": "setTitle", "type": "string"},
    "plot": {"func": "setPlot", "type": "string"},
    "mpaa": {"func": "setMpaa", "type": "string"},
    "mediatype": {"func": "setMediaType", "type": "string"},
    "tvshowtitle": {"func": "setTvShowTitle", "type": "string"},
    "premiered": {"func": "setPremiered", "type": "string"},
    "aired": {"func": "setFirstAired", "type": "string"},
    "year": {"func": "setYear", "type": "int"},
    "duration": {"func": "setDuration", "type": "int"},
    "episode": {"func": "setEpisode", "type": "int"},
    "season": {"func": "setSeason", "type": "int"},
    "studio": {"func": "setStudios", "type": "list"},
    "genre": {"func": "setGenres", "type": "list"},
    "country": {"func": "setCountries", "type": "list"},
    "cast": {"func": "setCast", "type": "actor"},
    "director": {"func": "setDirectors", "type": "list"},
}


class CoupangRun:
    """Kodi 플러그인 요청을 처리하는 메인 컨트롤러."""

    def __init__(self, addon_url, handle, params):
        self._addon_url = addon_url
        self._addon_handle = handle
        self.main_params = params

        self.CoupangObj = Coupang()
        self.CoupangObj.CP_COOKIE_FILENAME = xbmcvfs.translatePath(os.path.join(__profile__, "cp_cookies.json"))
        self.CoupangObj.CP_DEVICE_FILENAME = xbmcvfs.translatePath(os.path.join(__profile__, "cp_device.json"))
        self.CoupangObj.CP_TV_SESSION_FILENAME = xbmcvfs.translatePath(os.path.join(__profile__, "cp_tv_session.json"))
        self.CoupangObj.init_tv_auth(
            self.CoupangObj.CP_TV_SESSION_FILENAME,
            self.CoupangObj.CP_DEVICE_FILENAME,
        )
        self._sync_tv_linked_setting()

    def _sync_tv_linked_setting(self):
        try:
            __addon__.setSetting("tv_linked", "true" if self.CoupangObj.is_tv_mode() else "false")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Kodi UI / 설정 헬퍼
    # ------------------------------------------------------------------

    def addon_noti(self, message):
        try:
            xbmcgui.Dialog().notification(__addonname__, message)
        except Exception:
            pass

    def addon_log(self, message):
        xbmc.log("[{}-{}]: {}".format(__addonid__, __version__, message), level=xbmc.LOGINFO)

    def _icon_path(self, filename):
        return os.path.join(xbmcaddon.Addon().getAddonInfo("path"), "img", filename)

    def get_keyboard_input(self, title):
        kb = xbmc.Keyboard()
        kb.setHeading(title)
        xbmc.sleep(500)
        kb.doModal()
        return kb.getText() if kb.isConfirmed() else None

    def get_settings_profile_index(self):
        try:
            return int(__addon__.getSetting("profile") or 0)
        except Exception:
            return 0

    def get_settings_exclusion21(self):
        return __addon__.getSetting("exclusion21") != "false"

    def get_settings_totalsearch(self):
        return (
            __addon__.getSetting("local_search") == "true",
            __addon__.getSetting("local_history") == "true",
            __addon__.getSetting("total_search") == "true",
            __addon__.getSetting("total_history") == "true",
            __addon__.getSetting("menu_bookmark") == "true",
        )

    def get_settings_makebookmark(self):
        return __addon__.getSetting("make_bookmark") == "true"

    def set_winEpisodeOrderby(self, orderby):
        __addon__.setSetting("coupang_orderby", orderby)

    def get_winEpisodeOrderby(self):
        return __addon__.getSetting("coupang_orderby") or "asc"

    def add_dir(
        self,
        label,
        sublabel="",
        img="",
        infoLabels=None,
        isFolder=True,
        params="",
        isLink=False,
        ContextMenu=None,
    ):
        url = "{}?{}".format(self._addon_url, urllib.parse.urlencode(params))
        title = "{} < {} >".format(label, sublabel) if sublabel else label
        img = img or "DefaultFolder.png"

        listitem = xbmcgui.ListItem(title)
        if isinstance(img, dict):
            listitem.setArt(img)
        else:
            listitem.setArt({"thumb": img, "poster": img})

        if infoLabels:
            if self.CoupangObj.KodiVersion >= 20:
                self.Set_InfoTag(listitem.getVideoInfoTag(), infoLabels)
            else:
                listitem.setInfo("Video", infoLabels)

        if not isFolder and not isLink:
            listitem.setProperty("IsPlayable", "true")
        if ContextMenu:
            listitem.addContextMenuItems(ContextMenu)

        xbmcplugin.addDirectoryItem(self._addon_handle, url, listitem, isFolder)

    def Set_InfoTag(self, video_info_tag, info_labels):
        for key, value in info_labels.items():
            if value is None or key not in INFO_CONVERT_KEY:
                continue
            spec = INFO_CONVERT_KEY[key]
            setter = getattr(video_info_tag, spec["func"])
            val_type = spec["type"]
            if val_type == "string":
                setter(str(value))
            elif val_type == "int":
                setter(int(value) if isinstance(value, int) else 0)
            elif val_type == "actor":
                if value:
                    setter([xbmc.Actor(name) for name in value])
            elif val_type == "list":
                setter(value if isinstance(value, list) else [value])

    # ------------------------------------------------------------------
    # 인증 (TV 6자리 기기연동 / 로그아웃 / 레거시 쿠키 호환)
    # ------------------------------------------------------------------

    def CP_logout(self):
        ret = xbmcgui.Dialog().yesno(__language__(30905), __language__(30906))
        if not ret:
            return
        if os.path.isfile(self.CoupangObj.CP_COOKIE_FILENAME):
            os.remove(self.CoupangObj.CP_COOKIE_FILENAME)
        if self.CoupangObj.TV_AUTH:
            self.CoupangObj.TV_AUTH.clear_session()
            self._sync_tv_linked_setting()
        self._sync_tv_linked_setting()
        self.addon_noti(__language__(30904))

    def CP_tv_login(self):
        progress = xbmcgui.DialogProgress()
        progress.create("쿠팡플레이 TV 기기연동", "기기연동 코드를 요청하는 중입니다...")
        profile_idx = self.get_settings_profile_index()

        def format_code(code):
            return "{} {}".format(code[:3], code[3:]) if len(code) == 6 else code

        def on_code(code):
            msg = (
                "연동 코드: [B]{}[/B]\n"
                "모바일 쿠팡플레이 앱 -> 프로필 -> 새 기기 연결하기\n"
                "위 6자리 코드를 입력해 주세요. (남은 시간: 180초)"
            ).format(format_code(code))
            progress.update(0, msg)

        def on_tick(code, remaining):
            pct = int(max(0, min(100, (180 - remaining) * 100 / 180)))
            msg = (
                "연동 코드: [B]{}[/B]\n"
                "모바일 쿠팡플레이 앱 -> 프로필 -> 새 기기 연결하기\n"
                "위 6자리 코드를 입력해 주세요. (남은 시간: {}초)"
            ).format(format_code(code), remaining)
            progress.update(pct, msg)

        ok, reason = self.CoupangObj.TV_AUTH.start_device_link(
            profile_index=profile_idx,
            on_code=on_code,
            on_tick=on_tick,
            is_canceled=progress.iscanceled,
            timeout=180,
        )
        progress.close()

        if ok:
            self.CoupangObj.sync_tv_to_cp()
            self._sync_tv_linked_setting()
            self.addon_noti(__language__(30918))
            return True
        if reason != "canceled":
            self.addon_noti("{} ({})".format(__language__(30903), reason))
        return False

    def option_check(self):
        profile_idx = self.get_settings_profile_index()
        if self.CoupangObj.is_tv_mode():
            if self.CoupangObj.TV_AUTH.ensure_valid_token(profile_index=profile_idx):
                self.CoupangObj.sync_tv_to_cp()
                return
            self.CoupangObj.TV_AUTH.clear_session()
            self._sync_tv_linked_setting()

        if self.cookiefile_check():
            if self.CoupangObj.CP["SESSION"].get("bm_sv_ex", 0) < int(time.time()):
                if self.CoupangObj.Get_CP_profile():
                    return
            else:
                return

        if self.CP_tv_login():
            return
        sys.exit()

    def cookiefile_check(self):
        try:
            with open(self.CoupangObj.CP_COOKIE_FILENAME, "r", encoding="utf-8") as fp:
                json_data = json.load(fp)
        except Exception:
            return False
        self.CoupangObj.CP = json_data
        try:
            if self.CoupangObj.CP["ACCOUNT"]["cpid"] != "eHh4eHg=":
                self.CoupangObj.Init_CP()
                return False
        except Exception:
            self.CoupangObj.Init_CP()
            return False
        return True

    # ------------------------------------------------------------------
    # 메인 메뉴 / 카테고리 / 테마 / 시즌 / 에피소드
    # ------------------------------------------------------------------

    def dp_Main_List(self, args):
        local_search, local_history, total_search, total_history, menu_bookmark = self.get_settings_totalsearch()
        visibility = {
            "LOCAL_SEARCH": local_search,
            "SEARCH_HISTORY": local_history,
            "TOTAL_SEARCH": total_search,
            "TOTAL_HISTORY": total_history,
            "MENU_BOOKMARK": menu_bookmark,
        }
        if self.CoupangObj.is_tv_mode():
            profile_name = self.CoupangObj.TV_AUTH.session.get("profileName") or "기본"
            self.add_dir(
                "[프로필 전환] 현재: {}".format(profile_name),
                infoLabels={"title": "프로필 전환", "plot": "쿠팡플레이 계정의 프로필을 전환합니다."},
                isFolder=False,
                params={"mode": "SWITCH_PROFILE"},
                isLink=True,
            )
            self.add_dir(
                "이어보기 (시청 중인 콘텐츠)",
                img=self._icon_path("history.png"),
                infoLabels={"title": "이어보기", "plot": "쿠팡플레이 계정에서 시청 중인 콘텐츠를 이어서 재생합니다."},
                isFolder=True,
                params={"mode": "CONTINUE_WATCHING"},
            )
            self.add_dir(
                "찜한 콘텐츠 (마이리스트)",
                img=self._icon_path("bookmark.png"),
                infoLabels={"title": "찜한 콘텐츠", "plot": "쿠팡플레이 계정에 찜해 둔 콘텐츠 목록입니다."},
                isFolder=True,
                params={"mode": "MY_LIST"},
            )

        for group in MAIN_GROUP:
            mode = group.get("mode")
            if mode in visibility and not visibility[mode]:
                continue

            title = group.get("title")
            params = {
                "mode": mode,
                "vType": group.get("vType"),
                "collectionId": group.get("collectionId"),
                "page": "1",
            }
            if mode == "LOCAL_SEARCH":
                params["historyyn"] = "Y"

            is_link = mode in ("XXX", "TOTAL_SEARCH", "TOTAL_HISTORY", "MENU_BOOKMARK")
            info = None if mode == "XXX" else {"title": title, "plot": title}
            icon = self._icon_path(group["icon"]) if "icon" in group else ""
            self.add_dir(title, img=icon, infoLabels=info, isFolder=not is_link, params=params, isLink=is_link)
        xbmcplugin.endOfDirectory(self._addon_handle)

    def dp_Category_GroupList(self, args):
        vtype = args.get("vType")
        self.addon_log("Category_Group : {}".format(vtype))
        for group in self.CoupangObj.Get_Category_GroupList(vtype):
            title = group.get("title")
            if self.get_settings_exclusion21() and title == "성인":
                continue
            info = {"mediatype": "tvshow", "plot": group.get("pre_title")}
            params = {
                "mode": "CATEGORY_LIST",
                "collectionId": group.get("collectionId"),
                "vType": group.get("category"),
                "page": "1",
            }
            self.add_dir(title, infoLabels=info, isFolder=True, params=params)
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Theme_GroupList(self, args):
        vtype = args.get("vType")
        self.addon_log("Theme_Group : {}".format(vtype))
        for group in self.CoupangObj.Get_Theme_GroupList(vtype):
            info = {"mediatype": "tvshow", "plot": group.get("pre_title")}
            params = {
                "mode": "CATEGORY_LIST",
                "collectionId": group.get("collectionId"),
                "vType": group.get("category"),
                "page": "1",
            }
            self.add_dir(group.get("title"), infoLabels=info, isFolder=True, params=params)
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Event_GroupList(self, args):
        for group in self.CoupangObj.Get_Event_GroupList():
            info = {"mediatype": "tvshow", "plot": group.get("pre_title")}
            params = {"mode": "EVENT_GAMELIST", "collectionId": group.get("collectionId"), "vType": "LIVE"}
            self.add_dir(group.get("title"), infoLabels=info, isFolder=True, params=params)
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Event_GameList(self, args):
        for game in self.CoupangObj.Get_Event_GameList(args.get("collectionId")):
            title = game.get("title")
            info = {"mediatype": "tvshow", "title": title, "plot": game.get("addInfo")}
            params = {"mode": "EVENT_LIST", "id": game.get("id"), "asis": game.get("asis"), "title": title}
            self.add_dir(title, sublabel=game.get("starttm"), img=game.get("thumbnail"), infoLabels=info, isFolder=True, params=params)
        xbmcplugin.setContent(self._addon_handle, "tvshows")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Event_List(self, args):
        for item in self.CoupangObj.Get_Event_List(args.get("id")):
            title = item.get("title")
            asis = item.get("asis")
            info = {"mediatype": "episode", "title": title, "plot": asis, "duration": item.get("duration")}
            params = {"mode": asis, "id": item.get("id"), "asis": asis, "title": title}
            self.add_dir(title, sublabel=item.get("starttm"), img=item.get("thumbnail"), infoLabels=info, isFolder=False, params=params)
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def _make_bookmark_menu(self, video_id, vid_type, title):
        if not self.get_settings_makebookmark():
            return None
        bm_str = urllib.parse.quote(json.dumps({
            "videoid": video_id,
            "vidtype": vid_type,
            "vtitle": title,
            "vsubtitle": "",
        }))
        return [("(통합) 찜 영상에 추가", "RunPlugin(plugin://plugin.video.coupangm/?mode=SET_BOOKMARK&bm_param={})".format(bm_str))]

    def dp_Category_List(self, args):
        vtype = args.get("vType")
        collection_id = args.get("collectionId")
        page_int = int(args.get("page"))
        self.addon_log("Category_List : {} - {}".format(vtype, collection_id))

        items, has_more = self.CoupangObj.Get_Category_List(vtype, collection_id, page_int)
        for item in items:
            title = item.get("title")
            item_id = item.get("id")
            thumb = item.get("thumbnail")
            mpaa = item.get("mpaa")
            duration = item.get("duration")
            asis = item.get("asis")
            badge = item.get("badge")
            year = item.get("year")
            season_list = item.get("seasonList")
            genre_list = item.get("genreList")

            if asis == "TVSHOW":
                mode = "SEASON_LIST"
                is_folder = True
                info = {
                    "mediatype": "tvshow",
                    "title": title,
                    "mpaa": mpaa,
                    "genre": genre_list,
                    "year": year,
                    "plot": "Year : {}\nSeason : {}".format(year, season_list),
                }
            else:
                mode = "MOVIE"
                is_folder = False
                info = {
                    "mediatype": "movie",
                    "title": title,
                    "mpaa": mpaa,
                    "genre": genre_list,
                    "duration": duration,
                    "year": year,
                    "plot": "({})".format(mpaa),
                }
                title = "{} ({})".format(title, year)

            params = {
                "mode": mode,
                "id": item_id,
                "asis": asis,
                "seasonList": season_list,
                "title": title,
                "thumbnail": thumb,
                "year": year,
            }
            ctx_menu = self._make_bookmark_menu(item_id, "movie" if vtype == "MOVIES" else "tvshow", title)
            self.add_dir(title, sublabel=badge, img=thumb, infoLabels=info, isFolder=is_folder, params=params, ContextMenu=ctx_menu)

        if has_more:
            next_params = {"mode": "CATEGORY_LIST", "collectionId": collection_id, "vType": vtype, "page": str(page_int + 1)}
            self.add_dir("[B]다음 페이지 >>[/B]", sublabel=str(page_int + 1), img=self._icon_path("next.png"), isFolder=True, params=next_params)

        xbmcplugin.setContent(self._addon_handle, "tvshows" if vtype == "TVSHOWS" else "movies")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Season_List(self, args):
        program_name = args.get("title")
        program_id = args.get("id")
        asis = args.get("asis")
        season_list = args.get("seasonList")
        thumb = args.get("thumbnail")
        year = args.get("year")

        if not season_list:
            season_list = self.CoupangObj.Get_vInfo(program_id).get("seasonList", "")

        seasons = season_list.split(",") if season_list else [""]
        if len(seasons) > 1:
            for season in seasons:
                info = {"mediatype": "tvshow", "plot": "{} ({})".format(program_name, year)}
                params = {
                    "mode": "EPISODE_LIST",
                    "programid": program_id,
                    "programnm": program_name,
                    "season": season,
                    "asis": asis,
                    "programimg": thumb,
                    "page": "1",
                }
                try:
                    parsed_thumb = json.loads(thumb.replace("'", '"'))
                except Exception:
                    parsed_thumb = thumb
                self.add_dir("시즌 " + season, img=parsed_thumb, infoLabels=info, isFolder=True, params=params)
            xbmcplugin.setContent(self._addon_handle, "tvshows")
            xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)
        else:
            self.dp_Episode_List({
                "programid": program_id,
                "programnm": program_name,
                "season": season_list,
                "programimg": thumb,
                "page": "1",
            })

    def dp_Episode_List(self, args):
        program_id = args.get("programid")
        program_name = args.get("programnm")
        season = args.get("season")
        program_img = args.get("programimg")
        page_int = int(args.get("page"))

        episodes, has_more = self.CoupangObj.Get_Episode_List(
            program_id, season, page=page_int, orderby=self.get_winEpisodeOrderby()
        )
        for ep in episodes:
            ep_prefix = "{}x{}".format(season, ep.get("episode"))
            title = "{}. {}".format(ep_prefix, ep.get("title"))
            info = {
                "mediatype": "episode",
                "mpaa": ep.get("mpaa"),
                "genre": ep.get("genreList"),
                "duration": ep.get("duration"),
                "year": ep.get("year"),
                "plot": "{} ({})\n\n{}".format(program_name, ep_prefix, ep.get("desc")),
            }
            params = {
                "mode": "VOD",
                "programid": program_id,
                "programnm": program_name,
                "title": title,
                "season": season,
                "id": ep.get("id"),
                "asis": ep.get("asis"),
                "thumbnail": ep.get("thumbnail"),
                "programimg": program_img,
            }
            self.add_dir(title, img=ep.get("thumbnail"), infoLabels=info, isFolder=False, params=params)

        if page_int == 1:
            if self.get_winEpisodeOrderby() == "desc":
                sort_title = "정렬순서변경 : 최신화부터 -> 1회부터"
                next_order = "asc"
            else:
                sort_title = "정렬순서변경 : 1회부터 -> 최신화부터"
                next_order = "desc"
            self.add_dir(
                sort_title,
                img=self._icon_path("sort.png"),
                infoLabels={"plot": "정렬순서를 변경합니다."},
                isFolder=False,
                params={"mode": "ORDER_BY", "orderby": next_order},
                isLink=True,
            )

        if has_more:
            next_params = {
                "mode": "EPISODE_LIST",
                "programid": program_id,
                "programnm": program_name,
                "season": season,
                "programimg": program_img,
                "page": str(page_int + 1),
            }
            self.add_dir("[B]다음 페이지 >>[/B]", sublabel=str(page_int + 1), img=self._icon_path("next.png"), isFolder=True, params=next_params)

        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    # ------------------------------------------------------------------
    # 영상 재생 (Widevine DASH / HLS)
    # ------------------------------------------------------------------

    def play_VIDEO(self, args):
        mediacode = args.get("id")
        asis = args.get("asis")

        if asis == "HIGHLIGHT":
            streaming_url, drm_license = self.CoupangObj.GetEventURL(mediacode, asis)
        elif asis == "LIVE":
            streaming_url, drm_license = self.CoupangObj.GetEventURL_Live(mediacode, asis)
        else:
            streaming_url, drm_license = self.CoupangObj.GetBroadURL(mediacode)

        self.addon_log("asis, url : {} - {} - {}".format(asis, mediacode, streaming_url))
        if not streaming_url:
            self.addon_noti(drm_license or __language__(30907))
            return

        if asis == "EPISODE":
            referer = "https://www.coupangplay.com/play/{}/episode?titleId={}&type=EPISODE&sourceType=page_discover_title_detail%3Apage_discover_feed".format(
                mediacode, mediacode
            )
        elif asis == "MOVIE":
            referer = "https://www.coupangplay.com/play/{}/movie?sourceType=page_discover_feed".format(mediacode)
        else:
            referer = "https://www.coupangplay.com/play/" + mediacode

        item = xbmcgui.ListItem(path=streaming_url)
        post_fix = self.CoupangObj.Get_Url_PostFix(streaming_url)
        protocol = "hls" if post_fix == "m3u8" else "mpd"

        if self.CoupangObj.is_tv_mode():
            cdn_headers = {"User-Agent": "ExoPlayerLib/2.18.1 (Linux;Android 11)"}
            stream_headers = self.CoupangObj.make_stream_header(cdn_headers, {})
            lic_headers = self.CoupangObj.make_stream_header(self.CoupangObj.TV_AUTH.build_headers(), {})
        else:
            raw_headers = {"user-agent": self.CoupangObj.USER_AGENT, "referer": referer}
            raw_cookies = {k: v for k, v in self.CoupangObj.CP["COOKIES"].items() if k in COOKIES_DEFAULT}
            stream_headers = self.CoupangObj.make_stream_header(raw_headers, raw_cookies)
            lic_headers = stream_headers

        item.setContentLookup(False)
        item.setProperty("inputstream", "inputstream.adaptive")
        if self.CoupangObj.KodiVersion <= 20:
            item.setProperty("inputstream.adaptive.manifest_type", protocol)
        item.setProperty("inputstream.adaptive.stream_headers", stream_headers)
        item.setProperty("inputstream.adaptive.manifest_headers", stream_headers)

        if drm_license:
            drm = "com.widevine.alpha"
            inputstreamhelper.Helper(protocol, drm=drm).check_inputstream()
            item.setProperty("inputstream.adaptive.license_type", drm)
            item.setProperty("inputstream.adaptive.license_key", "{}|{}|R{{SSM}}|".format(drm_license, lic_headers))
            item.setMimeType("application/dash+xml")
        else:
            item.setMimeType("application/x-mpegURL")

        xbmcplugin.setResolvedUrl(self._addon_handle, True, item)

        try:
            if asis == "MOVIE":
                self.Save_Watched_List("movie", {"code": mediacode, "asis": asis, "title": args.get("title"), "img": args.get("thumbnail")})
            elif asis == "EPISODE":
                self.Save_Watched_List(
                    "tvshow",
                    {
                        "code": args.get("programid"),
                        "asis": asis,
                        "title": "{} <{}>".format(args.get("title"), args.get("programnm")),
                        "img": args.get("programimg"),
                    },
                )
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 검색 / 시청이력 / 북마크
    # ------------------------------------------------------------------

    def dp_Global_Search(self, args):
        mode = args.get("mode")
        target = "TOTAL_SEARCH" if mode == "TOTAL_SEARCH" else "TOTAL_HISTORY"
        xbmc.executebuiltin("Dialog.Close(all,true)")
        xbmc.executebuiltin('ActivateWindow(10025,"plugin://plugin.video.searchm/?mode={}",return)'.format(target))

    def dp_Bookmark_Menu(self, args):
        xbmc.executebuiltin("Dialog.Close(all,true)")
        xbmc.executebuiltin('ActivateWindow(10025,"plugin://plugin.video.bookmarkm/",return)')

    def dp_Search_List(self, args):
        page_int = int(args.get("page"))
        search_key = args.get("search_key") or self.get_keyboard_input(__language__(30908))
        if not search_key:
            return

        items, has_more = self.CoupangObj.Get_Search_List(search_key, page_int)
        for item in items:
            item_id = item.get("id")
            title = item.get("title")
            asis = item.get("asis")
            thumb = item.get("thumbnail")
            mpaa = item.get("mpaa")
            year = item.get("year")
            duration = item.get("duration")
            badge = item.get("badge")

            if asis == "TVSHOW":
                mode, is_folder = "SEASON_LIST", True
                info = {"mediatype": "tvshow", "title": title, "mpaa": mpaa, "year": year, "plot": "Year : {}".format(year)}
            elif asis == "MOVIE":
                mode, is_folder = "MOVIE", False
                info = {"mediatype": "movie", "title": title, "mpaa": mpaa, "duration": duration, "year": year, "plot": "({})".format(mpaa)}
                title = "{} ({})".format(title, year)
            elif asis == "HIGHLIGHT":
                mode, is_folder = "HIGHLIGHT", False
                info = {"mediatype": "episode", "title": title, "duration": duration, "plot": mode}
            else:
                mode, is_folder = "LIVE", False
                info = {"mediatype": "episode", "title": title, "plot": mode}

            params = {
                "mode": mode,
                "id": item_id,
                "asis": asis,
                "seasonList": "",
                "title": title,
                "thumbnail": json.dumps(thumb, separators=(",", ":")),
                "year": year,
            }
            ctx_menu = self._make_bookmark_menu(item_id, "movie" if asis == "MOVIE" else "tvshow", title) if asis not in ("HIGHLIGHT", "") else None
            self.add_dir(title, sublabel=badge, img=thumb, infoLabels=info, isFolder=is_folder, params=params, ContextMenu=ctx_menu)

        if has_more:
            next_params = {"mode": "LOCAL_SEARCH", "search_key": search_key, "page": str(page_int + 1)}
            self.add_dir("[B]다음 페이지 >>[/B]", sublabel=str(page_int + 1), img=self._icon_path("next.png"), isFolder=True, params=next_params)

        xbmcplugin.setContent(self._addon_handle, "movies")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=True)
        if args.get("historyyn") == "Y":
            self.Save_Searched_List(search_key)

    def _history_file(self, stype):
        if stype == "search":
            return SEARCHED_FILE_NAME
        if stype in ("tvshow", "movie"):
            return xbmcvfs.translatePath(os.path.join(__profile__, "watchedlist_{}.txt".format(stype)))
        return ""

    def Load_List_File(self, stype):
        filename = self._history_file(stype)
        if not filename:
            return []
        try:
            with open(filename, "r", encoding="utf-8") as fp:
                return fp.readlines()
        except Exception:
            return []

    def Save_Watched_List(self, stype, in_params):
        try:
            filename = self._history_file(stype)
            old_lines = self.Load_List_File(stype)
            new_id = in_params.get("code", "").strip()
            with open(filename, "w", encoding="utf-8") as fp:
                fp.write(urllib.parse.urlencode(in_params) + "\n")
                count = 0
                for line in old_lines:
                    old_id = dict(urllib.parse.parse_qsl(line)).get("code", "").strip()
                    if new_id != old_id:
                        fp.write(line)
                        count += 1
                        if count >= 50:
                            break
        except Exception:
            pass

    def Save_Searched_List(self, search_key):
        try:
            key = search_key.strip()
            old_lines = self.Load_List_File("search")
            with open(SEARCHED_FILE_NAME, "w", encoding="utf-8") as fp:
                fp.write(key + "\n")
                count = 0
                for line in old_lines:
                    item = line.strip()
                    if item and item != key:
                        fp.write(item + "\n")
                        count += 1
                        if count >= 50:
                            break
        except Exception:
            pass

    def dp_Search_History(self, args):
        for raw_key in self.Load_List_File("search"):
            key = raw_key.strip()
            if not key:
                continue
            params = {"mode": "LOCAL_SEARCH", "search_key": key, "page": "1", "historyyn": "Y"}
            del_q = urllib.parse.urlencode({"mode": "SEARCH_REMOVE", "delType": "SEARCH_ONE", "skey": key, "vType": "-"})
            ctx_menu = [("선택된 검색어 ( {} ) 삭제".format(key), "RunPlugin(plugin://plugin.video.coupangm/?{})".format(del_q))]
            self.add_dir(key, isFolder=True, params=params, ContextMenu=ctx_menu)

        self.add_dir(
            "** 검색목록 전체삭제 (개별삭제는 팝업메뉴 사용) **",
            img=self._icon_path("delete.png"),
            infoLabels={"plot": "검색목록 전체를 삭제합니다."},
            isFolder=False,
            params={"mode": "SEARCH_REMOVE", "delType": "SEARCH_ALL", "skey": "-", "vType": "-"},
            isLink=True,
        )
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Listfile_Delete(self, args):
        del_type = args.get("delType")
        skey = args.get("skey")
        vtype = args.get("vType")
        msg_map = {
            "SEARCH_ALL": 30911,
            "SEARCH_ONE": 30912,
            "WATCH_ALL": 30913,
            "WATCH_ONE": 30916,
        }
        if not xbmcgui.Dialog().yesno(__language__(msg_map[del_type]), __language__(30906)):
            sys.exit()

        if del_type == "SEARCH_ALL":
            if os.path.isfile(SEARCHED_FILE_NAME):
                os.remove(SEARCHED_FILE_NAME)
        elif del_type == "SEARCH_ONE":
            lines = [line for line in self.Load_List_File("search") if line.strip() != skey]
            with open(SEARCHED_FILE_NAME, "w", encoding="utf-8") as fp:
                fp.writelines(lines)
        elif del_type == "WATCH_ALL":
            filename = self._history_file(vtype)
            if os.path.isfile(filename):
                os.remove(filename)
        elif del_type == "WATCH_ONE":
            filename = self._history_file(vtype)
            lines = [
                line for line in self.Load_List_File(vtype)
                if dict(urllib.parse.parse_qsl(line)).get("code", "").strip() != skey
            ]
            with open(filename, "w", encoding="utf-8") as fp:
                fp.writelines(lines)
        xbmc.executebuiltin("Container.Refresh")

    def dp_Watch_List(self, args):
        stype = args.get("stype")
        if not stype:
            for section in WATCH_GROUP:
                self.add_dir(section["title"], isFolder=True, params={"mode": section["mode"], "stype": section["stype"]})
            xbmcplugin.endOfDirectory(self._addon_handle)
            return

        for line in self.Load_List_File(stype):
            hist = dict(urllib.parse.parse_qsl(line))
            mediacode = hist.get("code", "").strip()
            title = hist.get("title", "").strip()
            thumb = hist.get("img", "").strip()
            asis = hist.get("asis", "").strip()
            try:
                thumb = json.loads(thumb.replace("'", '"'))
            except Exception:
                pass

            if stype == "movie":
                info = {"plot": title, "mediatype": "movie"}
                params = {"mode": "MOVIE", "id": mediacode, "asis": asis, "title": title, "thumbnail": thumb}
                is_folder = False
            else:
                info = {"plot": title, "mediatype": "episode"}
                params = {
                    "mode": "SEASON_LIST",
                    "id": mediacode,
                    "asis": asis,
                    "title": title,
                    "thumbnail": json.dumps(thumb, separators=(",", ":")),
                }
                is_folder = True

            del_q = urllib.parse.urlencode({"mode": "MYVIEW_REMOVE", "delType": "WATCH_ONE", "skey": mediacode, "vType": stype})
            ctx_menu = [("선택된 시청이력 ( {} ) 삭제".format(title), "RunPlugin(plugin://plugin.video.coupangm/?{})".format(del_q))]
            self.add_dir(title, img=thumb, infoLabels=info, isFolder=is_folder, params=params, ContextMenu=ctx_menu)

        self.add_dir(
            "** 시청목록 전체삭제 (개별삭제는 팝업메뉴 사용) **",
            img=self._icon_path("delete.png"),
            infoLabels={"plot": "시청목록을 삭제합니다."},
            isFolder=False,
            params={"mode": "MYVIEW_REMOVE", "delType": "WATCH_ALL", "skey": "-", "vType": stype},
            isLink=True,
        )
        xbmcplugin.setContent(self._addon_handle, "movies" if stype == "movie" else "tvshows")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Set_Bookmark(self, args):
        bm = json.loads(urllib.parse.unquote(args.get("bm_param")))
        if not xbmcgui.Dialog().yesno(__language__(30914), "{} \n\n{}".format(bm.get("vtitle"), __language__(30915))):
            return
        video_info = self.CoupangObj.GetBookmarkInfo(bm.get("videoid"), bm.get("vidtype"))
        bm_param = urllib.parse.quote(json.dumps(video_info))
        xbmc.executebuiltin("RunPlugin(plugin://plugin.video.bookmarkm/?mode=SET_BOOKMARK&bm_param={})".format(bm_param))

    # ------------------------------------------------------------------
    # 스포츠 / 패스 UI
    # ------------------------------------------------------------------

    def sp_MultiHero_LiveList(self, args):
        for vod in self.CoupangObj.Sports_MultiHero_LiveList():
            sublabel = vod.get("startDate") or ""
            if vod.get("subType"):
                sublabel = "{}, {}".format(sublabel, vod["subType"])
            info = {"mediatype": "episodes", "plot": vod.get("title")}
            params = {"mode": "LIVE", "asis": "LIVE", "id": vod.get("id")}
            self.add_dir(vod.get("title"), sublabel=sublabel, img=vod.get("image"), infoLabels=info, isFolder=False, params=params)
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def sp_Mainlist_League(self, args):
        live_list = self.CoupangObj.Sports_MultiHero_LiveList()
        if live_list:
            info = {"mediatype": "episodes", "plot": self.CoupangObj.MakeText_FreeList(live_list, titleName="preTitle")}
            self.add_dir("@ 주요 예정경기 @", img=live_list[0]["image"], infoLabels=info, isFolder=True, params={"mode": "SPORTS_MULT_HERO"})

        for league in self.CoupangObj.Sports_Mainlist_League():
            name = league.get("league_name")
            params = {"mode": "SPORTS_LEAGUE_FEEDLIST", "league_id": league.get("league_id"), "league_name": name}
            self.add_dir(name, img=league.get("logoUrl"), infoLabels={"mediatype": "episodes", "plot": name}, isFolder=True, params=params)
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def sp_League_FeedList(self, args):
        league_id = args.get("league_id")
        league_name = args.get("league_name")
        for feed in self.CoupangObj.Sports_League_FeedList(league_id):
            info = {"mediatype": "episodes", "plot": "{}\n\n{}".format(league_name, feed.get("preText"))}
            params = {
                "mode": "SPORTS_FEED_VOD",
                "subMode": feed.get("subMode"),
                "league_id": league_id,
                "game_id": feed.get("gameID"),
            }
            self.add_dir(feed.get("row_name"), img=feed.get("image"), infoLabels=info, isFolder=True, params=params)

        self.add_dir("@ 시즌별 동영상 @", infoLabels={"mediatype": "episodes", "plot": "@ 시즌별 동영상 @"}, isFolder=True, params={"mode": "SPORTS_SEASON_GROUP", "league_id": league_id})
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def sp_League_VodList(self, args):
        sub_mode = args.get("subMode")
        league_id = args.get("league_id")
        game_id = args.get("game_id")
        for vod in self.CoupangObj.Sports_League_VodList(sub_mode, league_id, game_id):
            info = {"mediatype": "episodes", "plot": vod.get("title"), "duration": vod.get("running_time")}
            if sub_mode == "SP_FEED_LIVE":
                params = {"mode": "LIVE", "asis": "LIVE", "id": vod.get("id")}
                sublabel = vod.get("startDate") or ""
                if vod.get("subType"):
                    sublabel = "{}, {}".format(sublabel, vod["subType"])
            else:
                params = {"mode": "HIGHLIGHT", "asis": "HIGHLIGHT", "id": vod.get("id")}
                sublabel = vod.get("subType") or ""
            self.add_dir(vod.get("title"), sublabel=sublabel, img=vod.get("image"), infoLabels=info, isFolder=False, params=params)
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def sp_Season_Group(self, args):
        league_id = args.get("league_id")
        for item in self.CoupangObj.Sports_Season_Group(league_id):
            season = item.get("season")
            params = {"mode": "SPORTS_SEASON_GAMELIST", "leagueID": league_id, "seasonID": season, "page": "1"}
            self.add_dir(season, infoLabels={"mediatype": "episodes", "plot": item.get("preText")}, isFolder=True, params=params)
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def sp_Season_GameList(self, args):
        league_id = args.get("leagueID")
        season_id = args.get("seasonID")
        page_int = int(args.get("page"))
        games = self.CoupangObj.Sports_Season_GameList(league_id, season_id, page_int)
        for game in games:
            params = {
                "mode": "SPORTS_SEASON_VODLIST",
                "leagueID": league_id,
                "seasonID": season_id,
                "gameID": game.get("id"),
                "page": args.get("page"),
            }
            self.add_dir(game.get("title"), sublabel=game.get("startDate"), img=game.get("image"), infoLabels={"mediatype": "episodes", "plot": game.get("preText")}, isFolder=True, params=params)

        if len(games) >= 10:
            next_params = {"mode": "SPORTS_SEASON_GAMELIST", "leagueID": league_id, "seasonID": season_id, "page": str(page_int + 1)}
            self.add_dir("[B]다음 페이지 >>[/B]", sublabel=str(page_int + 1), img=self._icon_path("next.png"), isFolder=True, params=next_params)
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def sp_Season_VodList(self, args):
        vods = self.CoupangObj.Sports_Season_GameVod(
            args.get("leagueID"), args.get("seasonID"), int(args.get("page")), args.get("gameID")
        )
        for vod in vods:
            info = {"mediatype": "episodes", "plot": vod.get("title"), "duration": vod.get("running_time")}
            params = {"mode": "HIGHLIGHT", "asis": "HIGHLIGHT", "id": vod.get("id")}
            self.add_dir(vod.get("title"), sublabel=vod.get("subType"), img=vod.get("image"), infoLabels=info, isFolder=False, params=params)
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Pass_Group(self, args):
        collection_id = args.get("collectionId")
        for group in self.CoupangObj.Get_Pass_GroupList(collection_id):
            params = {"mode": "PASS_VOD_LIST", "collectionId": collection_id, "obj_id": group.get("obj_id")}
            self.add_dir(group.get("title"), infoLabels={"mediatype": "episodes", "plot": group.get("preText")}, isFolder=True, params=params)
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Pass_VodList(self, args):
        for item in self.CoupangObj.Get_Pass_VodList(args.get("collectionId"), args.get("obj_id")):
            title = item.get("title")
            sub_type = item.get("sub_type")
            year = item.get("year")
            season_list = item.get("seasonList")
            mpaa = item.get("mpaa")

            if sub_type == "TVSHOW":
                mode, is_folder = "SEASON_LIST", True
                info = {
                    "mediatype": "tvshow",
                    "title": title,
                    "mpaa": mpaa,
                    "genre": item.get("genreList"),
                    "year": year,
                    "plot": "Year : {}\nSeason : {}".format(year, season_list),
                }
            else:
                mode, is_folder = "MOVIE", False
                info = {
                    "mediatype": "movie",
                    "title": title,
                    "mpaa": mpaa,
                    "genre": item.get("genreList"),
                    "duration": item.get("duration"),
                    "year": year,
                    "plot": "({})".format(mpaa),
                }
                title = "{} ({})".format(title, year)

            params = {
                "mode": mode,
                "id": item.get("id"),
                "asis": sub_type,
                "seasonList": season_list,
                "title": title,
                "thumbnail": item.get("thumbnail"),
                "year": year,
            }
            self.add_dir(title, sublabel=item.get("badge"), img=item.get("thumbnail"), infoLabels=info, isFolder=is_folder, params=params)
        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_setEpOrderby(self, args):
        self.set_winEpisodeOrderby(args.get("orderby"))
        xbmc.executebuiltin("Container.Refresh")

    # ------------------------------------------------------------------
    # 계정 서버 연동 UI (프로필 전환 / 이어보기 / 찜한 콘텐츠)
    # ------------------------------------------------------------------

    def dp_Switch_Profile(self, args):
        if not self.CoupangObj.is_tv_mode():
            self.addon_noti("TV 기기연동 로그인 후 사용할 수 있습니다.")
            return
        profiles = self.CoupangObj.TV_AUTH.list_profiles()
        if not profiles:
            self.addon_noti("프로필 목록을 불러오지 못했습니다.")
            return

        current_pid = self.CoupangObj.TV_AUTH.session.get("profileId") or ""
        labels = []
        for idx, prof in enumerate(profiles):
            name = prof.get("displayName") or prof.get("name") or "프로필 {}".format(idx + 1)
            tags = []
            if prof.get("kidsMode"):
                tags.append("키즈")
            if str(prof.get("profileId") or "") == current_pid:
                tags.append("현재")
            label = "{} ({})".format(name, ", ".join(tags)) if tags else name
            labels.append(label)

        selected = xbmcgui.Dialog().select("쿠팡플레이 프로필 선택", labels)
        if selected < 0:
            return
        chosen = profiles[selected]
        pid = str(chosen.get("profileId") or chosen.get("id") or "")
        name = str(chosen.get("displayName") or chosen.get("name") or "")
        if self.CoupangObj.TV_AUTH.select_profile(pid, name, kids_mode=bool(chosen.get("kidsMode"))):
            self.CoupangObj.sync_tv_to_cp()
            self.addon_noti("프로필 전환 완료: {}".format(name))
            xbmc.executebuiltin("Container.Refresh")

    def dp_Continue_Watching(self, args):
        items = self.CoupangObj.Get_Continue_Watching()
        for item in items:
            asis = item.get("asis")
            ep_title = item.get("title")
            parent_title = item.get("parentTitle")
            season = item.get("season")
            episode = item.get("episode")
            remaining = item.get("remaining") or ""
            thumb = item.get("thumbnail")
            ctx_menu = None

            if asis == "EPISODE" and parent_title:
                ep_tag = "{}x{}".format(season, episode) if season and episode else ""
                label = "{} - {} {}".format(parent_title, ep_tag, ep_title).strip()
                mode = "VOD"
                info = {
                    "mediatype": "episode",
                    "title": label,
                    "mpaa": item.get("mpaa"),
                    "duration": item.get("duration"),
                    "plot": item.get("desc") or label,
                }
                if item.get("parentId"):
                    series_q = urllib.parse.urlencode({
                        "mode": "SEASON_LIST",
                        "id": item["parentId"],
                        "asis": "TVSHOW",
                        "seasonList": "",
                        "title": parent_title,
                        "thumbnail": json.dumps(thumb, separators=(",", ":")),
                        "year": "",
                    })
                    ctx_menu = [("시리즈 전체 회차 보기", "Container.Update(plugin://plugin.video.coupangm/?{})".format(series_q))]
            elif asis == "LIVE":
                label = ep_title
                mode = "LIVE"
                info = {"mediatype": "episode", "title": label, "plot": label}
            else:
                label = ep_title
                mode = "MOVIE"
                info = {
                    "mediatype": "movie",
                    "title": label,
                    "mpaa": item.get("mpaa"),
                    "duration": item.get("duration"),
                    "plot": item.get("desc") or label,
                }

            params = {
                "mode": mode,
                "id": item.get("id"),
                "asis": asis,
                "title": label,
                "thumbnail": json.dumps(thumb, separators=(",", ":")),
                "programid": item.get("parentId") or "",
                "programnm": parent_title or "",
                "programimg": json.dumps(thumb, separators=(",", ":")),
            }
            url = "{}?{}".format(self._addon_url, urllib.parse.urlencode(params))
            display_title = "{} < {} >".format(label, remaining) if remaining else label
            listitem = xbmcgui.ListItem(display_title)
            listitem.setArt(thumb if isinstance(thumb, dict) else {"thumb": thumb, "poster": thumb})
            if self.CoupangObj.KodiVersion >= 20:
                tag = listitem.getVideoInfoTag()
                self.Set_InfoTag(tag, info)
                if item.get("lastPosition") and item.get("duration"):
                    tag.setResumePoint(float(item["lastPosition"]), float(item["duration"]))
            else:
                listitem.setInfo("Video", info)
            listitem.setProperty("IsPlayable", "true")
            if ctx_menu:
                listitem.addContextMenuItems(ctx_menu)
            xbmcplugin.addDirectoryItem(self._addon_handle, url, listitem, False)

        xbmcplugin.setContent(self._addon_handle, "episodes")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_My_List(self, args):
        items = self.CoupangObj.Get_My_List()
        for item in items:
            title = item.get("title")
            asis = item.get("asis")
            year = item.get("year")
            mpaa = item.get("mpaa")
            thumb = item.get("thumbnail")
            season_list = item.get("seasonList")

            if asis == "TVSHOW":
                mode, is_folder = "SEASON_LIST", True
                info = {
                    "mediatype": "tvshow",
                    "title": title,
                    "mpaa": mpaa,
                    "genre": item.get("genreList"),
                    "year": year,
                    "plot": "Year : {}\nSeason : {}".format(year, season_list),
                }
            elif asis in ("LIVE", "HIGHLIGHT"):
                mode, is_folder = asis, False
                info = {"mediatype": "episode", "title": title, "duration": item.get("duration"), "plot": title}
            else:
                mode, is_folder = "MOVIE", False
                info = {
                    "mediatype": "movie",
                    "title": title,
                    "mpaa": mpaa,
                    "genre": item.get("genreList"),
                    "duration": item.get("duration"),
                    "year": year,
                    "plot": "({})".format(mpaa),
                }
                if year:
                    title = "{} ({})".format(title, year)

            params = {
                "mode": mode,
                "id": item.get("id"),
                "asis": asis,
                "seasonList": season_list,
                "title": title,
                "thumbnail": json.dumps(thumb, separators=(",", ":")),
                "year": year,
            }
            self.add_dir(title, sublabel=item.get("badge"), img=thumb, infoLabels=info, isFolder=is_folder, params=params)

        xbmcplugin.setContent(self._addon_handle, "movies")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    def dp_Top20_List(self, args):
        items = self.CoupangObj.Get_Top20_List()
        for idx, item in enumerate(items, 1):
            title = item.get("title")
            item_id = item.get("id")
            thumb = item.get("thumbnail")
            mpaa = item.get("mpaa")
            duration = item.get("duration")
            asis = item.get("asis")
            year = item.get("year")
            season_list = item.get("seasonList")
            genre_list = item.get("genreList")
            ranked_title = "{}. {}".format(idx, title)

            if asis == "TVSHOW":
                mode, is_folder = "SEASON_LIST", True
                info = {
                    "mediatype": "tvshow",
                    "title": ranked_title,
                    "mpaa": mpaa,
                    "genre": genre_list,
                    "year": year,
                    "plot": "Year : {}\nSeason : {}".format(year, season_list),
                }
            else:
                mode, is_folder = "MOVIE", False
                info = {
                    "mediatype": "movie",
                    "title": ranked_title,
                    "mpaa": mpaa,
                    "genre": genre_list,
                    "duration": duration,
                    "year": year,
                    "plot": "({})".format(mpaa),
                }

            params = {
                "mode": mode,
                "id": item_id,
                "asis": asis,
                "seasonList": season_list,
                "title": title,
                "thumbnail": json.dumps(thumb, separators=(",", ":")),
                "year": year,
            }
            self.add_dir(ranked_title, sublabel=item.get("badge"), img=thumb, infoLabels=info, isFolder=is_folder, params=params)
        xbmcplugin.setContent(self._addon_handle, "movies")
        xbmcplugin.endOfDirectory(self._addon_handle, cacheToDisc=False)

    # ------------------------------------------------------------------
    # 메인 라우터
    # ------------------------------------------------------------------

    def coupang_main(self):
        self.CoupangObj.KodiVersion = int(xbmc.getInfoLabel("System.BuildVersion").split(".")[0])
        mode = self.main_params.get("mode")

        if mode == "LOGOUT":
            self.CP_logout()
            return
        if mode == "TV_LOGIN":
            if self.CoupangObj.is_tv_mode():
                prof_name = self.CoupangObj.TV_AUTH.session.get("profileName") or "연동됨"
                ret = xbmcgui.Dialog().yesno(
                    "쿠팡플레이 TV 기기연동",
                    "이미 기기연동이 완료되어 있습니다. (프로필: {})\n새로 다시 연동하시겠습니까?".format(prof_name),
                )
                if not ret:
                    return
            self.CP_tv_login()
            return

        self.option_check()

        routes = {
            None: self.dp_Main_List,
            "CATEGORY_GROUPLIST": self.dp_Category_GroupList,
            "THEME_GROUPLIST": self.dp_Theme_GroupList,
            "EVENT_GROUPLIST": self.dp_Event_GroupList,
            "EVENT_GAMELIST": self.dp_Event_GameList,
            "EVENT_LIST": self.dp_Event_List,
            "CATEGORY_LIST": self.dp_Category_List,
            "SEASON_LIST": self.dp_Season_List,
            "EPISODE_LIST": self.dp_Episode_List,
            "MOVIE": self.play_VIDEO,
            "VOD": self.play_VIDEO,
            "HIGHLIGHT": self.play_VIDEO,
            "LIVE": self.play_VIDEO,
            "WATCH": self.dp_Watch_List,
            "LOCAL_SEARCH": self.dp_Search_List,
            "SEARCH_HISTORY": self.dp_Search_History,
            "MYVIEW_REMOVE": self.dp_Listfile_Delete,
            "SEARCH_REMOVE": self.dp_Listfile_Delete,
            "TOTAL_SEARCH": self.dp_Global_Search,
            "TOTAL_HISTORY": self.dp_Global_Search,
            "MENU_BOOKMARK": self.dp_Bookmark_Menu,
            "SET_BOOKMARK": self.dp_Set_Bookmark,
            "SPORTS_MAINLIST_LEAGUE": self.sp_Mainlist_League,
            "SPORTS_LEAGUE_FEEDLIST": self.sp_League_FeedList,
            "SPORTS_FEED_VOD": self.sp_League_VodList,
            "SPORTS_MULT_HERO": self.sp_MultiHero_LiveList,
            "SPORTS_SEASON_GROUP": self.sp_Season_Group,
            "SPORTS_SEASON_GAMELIST": self.sp_Season_GameList,
            "SPORTS_SEASON_VODLIST": self.sp_Season_VodList,
            "PASS_GROUPLIST": self.dp_Pass_Group,
            "PASS_VOD_LIST": self.dp_Pass_VodList,
            "ORDER_BY": self.dp_setEpOrderby,
            "SWITCH_PROFILE": self.dp_Switch_Profile,
            "CONTINUE_WATCHING": self.dp_Continue_Watching,
            "MY_LIST": self.dp_My_List,
            "TOP20": self.dp_Top20_List,
        }
        handler = routes.get(mode)
        if handler:
            handler(self.main_params)
