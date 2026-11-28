# -*- coding: utf-8 -*-
"""CoupangPlay API 클라이언트 (Android TV 기기연동 모드 + 레거시 웹 쿠키 호환)."""

import base64
import datetime
import hashlib
import json
import random
import time
import urllib.parse

import requests
from bs4 import BeautifulSoup

from coupangTvAuth import (
    API_BASE as TV_API_BASE,
    CoupangTvAuth,
    DISCOVER_BASE as TV_DISCOVER_BASE,
)

try:
    from Cryptodome.Cipher import AES, PKCS1_OAEP
    from Cryptodome.Util import Padding
except ImportError:
    try:
        from Crypto.Cipher import AES, PKCS1_OAEP
        from Crypto.Util import Padding
    except ImportError:
        PKCS1_OAEP = AES = Padding = None

WEB_DOMAIN = "https://www.coupangplay.com"
WEB_DISCOVER_PREFIX = WEB_DOMAIN + "/api-discover/"

WEEKDAY_KO = ("월", "화", "수", "목", "금", "토", "일")

SPORTS_VOD_TYPE = {
    "LONG_HIGHLIGHT": "하이라이트",
    "SHORT_HIGHLIGHT": "하이라이트",
    "PREVIEW": "프리뷰",
    "FULL_MATCH": "다시보기",
    "KEY_MOMENT": "",
    "OTHER": "프로그램",
}
Sports_VODtype = SPORTS_VOD_TYPE

COOKIES_PROFILES = [
    "_fbp", "_ga", "_ga_WS2DFNF7E6", "_gcl_au", "#ak_bmsc", "bm_lso", "bm_s",
    "CT_AT", "CT_ATH", "CT_LSID", "device_id", "NEXT_LOCALE", "P_AT", "PCID",
    "prime_status", "session_web_id", "theme_mode", "token", "bm_so",
    "CT_DPOP", "bm_sv", "bm_mi",
]

COOKIES_DEFAULT = [
    "_fbp", "_ga", "_ga_WS2DFNF7E6", "_gcl_au", "ak_bmsc", "bm_lso", "bm_s",
    "CT_AT", "CT_ATH", "CT_LSID", "device_id", "NEXT_LOCALE", "P_AT", "PCID",
    "prime_status", "session_web_id", "theme_mode", "token", "bm_so",
    "CT_DPOP",
]

TV_HEADER_OVERRIDE_KEYS = {
    "cookie", "x-platform", "x-profileid", "x-profiletype", "x-pcid",
    "x-device-id", "user-agent", "authorization", "authorization2",
    "apikey", "x-app-version",
}


class Coupang:
    """CoupangPlay API 호출 및 데이터 파싱 코어 클래스."""

    def __init__(self):
        self.USER_AGENT = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/152.0.0.0 Safari/537.36"
        )
        self.MODEL = "Chrome_152"
        self.OS_VERSION = "152"
        self.x_app_version = "1.76.3"
        self.DEFAULT_HEADER = {"user-agent": self.USER_AGENT}
        self.API_DOMAIN = WEB_DOMAIN
        self.API_VIEWURL = TV_DISCOVER_BASE
        self.PAGE_LIMIT = 50
        self.SEARCH_LIMIT = 48
        self.KodiVersion = 20

        self.CP = {}
        self.Init_CP()

        self.CP_DEVICE_FILENAME = ""
        self.CP_COOKIE_FILENAME = ""
        self.CP_TV_SESSION_FILENAME = ""
        self.TV_AUTH = None

    # ------------------------------------------------------------------
    # TV 인증 초기화 및 요청 라우팅
    # ------------------------------------------------------------------

    def init_tv_auth(self, session_file, device_file):
        self.CP_TV_SESSION_FILENAME = session_file
        self.CP_DEVICE_FILENAME = device_file
        self.TV_AUTH = CoupangTvAuth(session_file, device_file)
        if self.TV_AUTH.has_session():
            self.sync_tv_to_cp()

    def is_tv_mode(self):
        return bool(self.TV_AUTH and self.TV_AUTH.has_session())

    def sync_tv_to_cp(self):
        """TV 세션 값을 기존 CP 딕셔너리 구조에도 동기화한다."""
        if not self.TV_AUTH:
            return
        session = self.TV_AUTH.session
        self.CP["COOKIES"]["PCID"] = str(session.get("pcId") or "")
        self.CP["COOKIES"]["device_id"] = str(self.TV_AUTH.get_device_id())
        self.CP["COOKIES"]["session_web_id"] = ""
        self.CP["SESSION"]["profileId"] = str(session.get("profileId") or "")
        self.CP["SESSION"]["accountId"] = str(session.get("accountId") or "")

    def _prepare_tv_request(self, url, params, headers):
        if url.startswith(WEB_DISCOVER_PREFIX):
            url = TV_DISCOVER_BASE + "/" + url[len(WEB_DISCOVER_PREFIX):]

        new_params = dict(params) if isinstance(params, dict) else params
        if isinstance(new_params, dict) and new_params.get("platform") == "WEBCLIENT":
            new_params["platform"] = "ANDROIDTV"

        tv_headers = self.TV_AUTH.build_headers()
        if isinstance(headers, dict):
            for key, value in headers.items():
                if key.lower() not in TV_HEADER_OVERRIDE_KEYS:
                    tv_headers[key] = value
        return url, new_params, tv_headers

    def callRequestCookies(
        self,
        jobtype,
        url,
        payload=None,
        json=None,
        params=None,
        headers=None,
        cookies=None,
        redirects=False,
    ):
        if self.is_tv_mode():
            tv_url, tv_params, tv_headers = self._prepare_tv_request(url, params, headers)
            resp = self._do_http(jobtype, tv_url, payload, json, tv_params, tv_headers, None, redirects)
            if resp.status_code == 401 and self.TV_AUTH.refresh_token():
                self.sync_tv_to_cp()
                tv_url, tv_params, tv_headers = self._prepare_tv_request(url, params, headers)
                resp = self._do_http(jobtype, tv_url, payload, json, tv_params, tv_headers, None, redirects)
            print("{} - {}".format(resp.status_code, resp.url))
            return resp

        req_headers = dict(self.DEFAULT_HEADER)
        if headers:
            req_headers.update(headers)
        resp = self._do_http(jobtype, url, payload, json, params, req_headers, cookies, redirects)
        print("{} - {}".format(resp.status_code, resp.url))
        return resp

    @staticmethod
    def _do_http(jobtype, url, payload, json_body, params, headers, cookies, redirects):
        if jobtype == "Get":
            return requests.get(
                url,
                params=params,
                headers=headers,
                cookies=cookies,
                allow_redirects=redirects,
                timeout=20,
            )
        return requests.post(
            url,
            data=payload,
            json=json_body,
            params=params,
            headers=headers,
            cookies=cookies,
            allow_redirects=redirects,
            timeout=20,
        )

    # ------------------------------------------------------------------
    # 파일/시간/유틸리티
    # ------------------------------------------------------------------

    def dic_To_jsonfile(self, filename, dic):
        if not filename:
            return
        with open(filename, "w", encoding="utf-8") as fp:
            json.dump(dic, fp, indent=4, ensure_ascii=False)

    def jsonfile_To_dic(self, filename):
        if not filename:
            return {}
        try:
            with open(filename, "r", encoding="utf-8") as fp:
                return json.load(fp)
        except Exception as exc:
            print(exc)
            return {}

    def TextFile_Save(self, filename, text):
        if not filename:
            return False
        try:
            with open(filename, "w", encoding="utf-8") as fp:
                fp.write(text)
            return True
        except Exception:
            return False

    def JsonFile_Save(self, filename, dic):
        if not filename:
            return False
        try:
            with open(filename, "w", encoding="utf-8") as fp:
                json.dump(dic, fp, indent=4, ensure_ascii=False)
            return True
        except Exception:
            return False

    def WebCookies_Load(self, wc_file):
        if AES is None or Padding is None:
            return False
        try:
            with open(wc_file, "r", encoding="utf-8") as fp:
                ciphertext = fp.read()
            plaintext = self.Web_DecryptPlaintext(ciphertext)
            self.CP = json.loads(plaintext)
            return True
        except Exception:
            return False

    def Web_DecryptKey(self):
        return b"kss2lym0kdw1lks3", b"6yhlJ4WF9ZIj6I8n"

    def Web_DecryptPlaintext(self, ciphertext):
        key, iv = self.Web_DecryptKey()
        cipher = AES.new(key, AES.MODE_CBC, iv)
        decrypted = Padding.unpad(cipher.decrypt(base64.standard_b64decode(ciphertext)), 16)
        return decrypted.decode("utf-8")

    def convert_TimeStr(self, datetime_str):
        try:
            dt = datetime.datetime.strptime(datetime_str[:16], "%Y-%m-%dT%H:%M") + datetime.timedelta(hours=9)
            return "{}({}) {}".format(dt.strftime("%Y-%m-%d"), WEEKDAY_KO[dt.weekday()], dt.strftime("%H:%M"))
        except Exception:
            return datetime_str

    def convert_DateStr(self, datetime_str):
        try:
            dt = datetime.datetime.strptime(datetime_str[:16], "%Y-%m-%dT%H:%M") + datetime.timedelta(hours=9)
            return "{}({})".format(dt.strftime("%Y-%m-%d"), WEEKDAY_KO[dt.weekday()])
        except Exception:
            return datetime_str

    def Get_Now_Datetime(self):
        return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9), "Asia/Seoul"))

    def GetNoCache(self):
        return int(time.time() * 1000)

    def generatePcId(self):
        return str(self.GetNoCache()) + str(random.random())[2:12]

    def generatePvId(self, genType="1"):
        digest = hashlib.md5(str(random.random()).encode("utf-8")).hexdigest()
        if genType == "1":
            return "{}-{}-{}-{}-{}".format(digest[:8], digest[8:12], digest[12:16], digest[16:20], digest[20:])
        return digest

    def Get_DeviceID(self):
        device_id = ""
        try:
            with open(self.CP_DEVICE_FILENAME, "r", encoding="utf-8") as fp:
                device_id = json.load(fp).get("device_id", "")
        except Exception:
            pass
        if not device_id:
            device_id = self.generatePvId(genType="1")
            try:
                with open(self.CP_DEVICE_FILENAME, "w", encoding="utf-8") as fp:
                    json.dump({"device_id": device_id}, fp, indent=4, ensure_ascii=False)
            except Exception:
                return ""
        return device_id

    def make_stream_header(self, headers, cookies):
        req_headers = dict(headers)
        if cookies:
            req_headers["cookie"] = "; ".join("{}={}".format(k, v) for k, v in cookies.items())
        return "&".join("{}={}".format(k, urllib.parse.quote(str(v))) for k, v in req_headers.items())

    def Init_CP(self):
        self.CP = {
            "ACCOUNT": {"cpid": "", "cppw": "", "cppf": "0"},
            "SESSION": {},
            "COOKIES": {},
        }

    def Save_session_acount(self, cpid, cppw, cppf):
        self.CP["ACCOUNT"]["cpid"] = base64.standard_b64encode(cpid.encode()).decode("utf-8")
        self.CP["ACCOUNT"]["cppw"] = base64.standard_b64encode(cppw.encode()).decode("utf-8")
        self.CP["ACCOUNT"]["cppf"] = str(cppf)

    def Load_session_acount(self):
        cpid = base64.standard_b64decode(self.CP["ACCOUNT"]["cpid"]).decode("utf-8")
        cppw = base64.standard_b64decode(self.CP["ACCOUNT"]["cppw"]).decode("utf-8")
        return cpid, cppw, self.CP["ACCOUNT"]["cppf"]

    def make_CP_DefaultCookies(self):
        return self.CP["COOKIES"]

    def make_Cookies_Str(self, cookies_key=None):
        keys = cookies_key or []
        parts = [
            "{}={};".format(k, v)
            for k, v in self.CP["COOKIES"].items()
            if not keys or k in keys
        ]
        return " ".join(parts).strip()

    def Get_Url_PostFix(self, in_url):
        path_parts = urllib.parse.urlparse(in_url).path.strip("/").split("/")
        last_segment = path_parts[-1] if path_parts else ""
        return last_segment.split(".")[-1] if "." in last_segment else last_segment

    def MakeText_FreeList(self, items, titleName="title"):
        lines = []
        try:
            for idx, item in enumerate(items):
                if idx >= 5:
                    lines.append("...")
                    break
                lines.append(str(item[titleName]))
        except Exception:
            return ""
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # 레거시 웹 프로필 갱신
    # ------------------------------------------------------------------

    def Get_CP_profile(self):
        if self.CP["SESSION"].get("bm_sv_ex", 0) > int(time.time()):
            print("bm_sv_ex ok")
            return True
        try:
            url = WEB_DOMAIN + "/api/profiles"
            headers = {
                "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "accept-language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
                "cache-control": "no-cache",
                "cookie": self.make_Cookies_Str(COOKIES_PROFILES),
                "user-agent": self.USER_AGENT,
            }
            resp = self.callRequestCookies("Get", url, headers=headers, redirects=True)
            if resp.status_code != 200:
                return False
            for cookie in resp.cookies:
                self.CP["COOKIES"][cookie.name] = cookie.value
            self.CP["SESSION"]["bm_sv_ex"] = int(time.time()) + 7200
        except Exception as exc:
            print(exc)
            return False
        self.dic_To_jsonfile(self.CP_COOKIE_FILENAME, self.CP)
        return True

    # ------------------------------------------------------------------
    # 이미지·배지 파싱 헬퍼
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_badge_text(item, sep=""):
        badge = item.get("badge")
        if not badge or not isinstance(badge, dict):
            return ""
        return sep.join(part.get("text", "") for part in badge.get("text", []) if isinstance(part, dict))

    @staticmethod
    def _extract_images_v1(images):
        images = images or {}
        poster = (images["poster"]["url"] + "?imwidth=350") if "poster" in images else ""
        story = (images["story-art"]["url"] + "?imwidth=600") if "story-art" in images else ""
        logo = (images["title-treatment"]["url"] + "?imwidth=300") if "title-treatment" in images else ""
        return {"poster": poster, "thumb": story, "clearlogo": logo, "fanart": story}

    @staticmethod
    def _extract_images_flat(images):
        images = images or {}
        poster = (images["poster_url"] + "?imwidth=350") if "poster_url" in images else ""
        story = (images["story_art_url"] + "?imwidth=600") if "story_art_url" in images else ""
        logo = (images["title_treatment_url"] + "?imwidth=300") if "title_treatment_url" in images else ""
        return {"poster": poster, "thumb": story, "clearlogo": logo, "fanart": story}

    # ------------------------------------------------------------------
    # 카테고리 / 테마 / 에피소드 / 상세 정보
    # ------------------------------------------------------------------

    def Get_Category_GroupList(self, vType):
        result = []
        web_section_map = {"ALL": "home", "TVSHOWS": "tv", "MOVIES": "movies"}

        if self.is_tv_mode():
            try:
                url = TV_DISCOVER_BASE + "/v3/discover/feed"
                params = {
                    "platform": "ANDROIDTV",
                    "region": "KR",
                    "locale": "ko",
                    "page": "1",
                    "perPage": "15",
                    "filterRestrictedContent": "false",
                    "preferRecoFeed": "true",
                    "preferMultiHeroMixedContentRow": "true",
                    "shouldIncludeTVOD": "true",
                    "category": vType,
                    "profile": self.CP["SESSION"].get("profileId", ""),
                }
                resp = self.callRequestCookies("Get", url, params=params, redirects=True)
                if resp.status_code != 200:
                    return []
                body = resp.json()
                for row in body.get("data", []):
                    if row.get("type") in ("Explores-Categories", "Explores"):
                        for item in row.get("data", []):
                            if item.get("collectionId"):
                                cid = item.get("collectionId")
                                cat = vType
                            else:
                                cid = item.get("id")
                                cat = web_section_map.get(vType, "home")
                            if cid:
                                result.append({
                                    "collectionId": cid,
                                    "title": item.get("name") or item.get("title") or "",
                                    "category": cat,
                                    "pre_title": "",
                                })
                        if result:
                            break
            except Exception as exc:
                print(exc)
                return []
            return result

        try:
            section = web_section_map.get(vType, "home")
            url = "{}/{}".format(self.API_DOMAIN, section)
            headers = {
                "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "accept-language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
                "cache-control": "no-cache",
                "cookie": self.make_Cookies_Str(COOKIES_DEFAULT),
            }
            resp = self.callRequestCookies("Get", url, headers=headers, redirects=True)
            if resp.status_code != 200:
                return []
            soup = BeautifulSoup(resp.text, "html.parser")
            script = soup.find("script", id="__NEXT_DATA__", type="application/json")
            next_data = json.loads(script.string.strip())
            for row in next_data["props"]["pageProps"]["initialFeedData"]["data"]:
                if row.get("type") == "Explores-Categories":
                    for item in row.get("data", []):
                        result.append({
                            "collectionId": item.get("id"),
                            "title": item.get("name"),
                            "category": section,
                            "pre_title": "",
                        })
                    break
        except Exception as exc:
            print(exc)
            return []
        return result

    def Get_Category_List(self, vType, collectionId, page_int):
        items = []
        has_more = False
        try:
            if vType in ("home", "tv", "movies"):
                url = "{}/api-discover/v1/discover/categories/{}/titles".format(self.API_DOMAIN, collectionId)
                params = {
                    "platform": "WEBCLIENT",
                    "page": str(page_int),
                    "perPage": str(self.PAGE_LIMIT),
                    "locale": "ko",
                    "sort": "",
                }
                headers = {
                    "x-pcid": self.CP["COOKIES"].get("PCID", ""),
                    "x-profileid": self.CP["SESSION"].get("profileId", ""),
                    "x-platform": "WEBCLIENT",
                    "x-app-version": self.x_app_version,
                }
            else:
                url = "{}/api-discover/v1/discover/collections/{}/titles".format(self.API_DOMAIN, collectionId)
                params = {
                    "platform": "WEBCLIENT",
                    "locale": "ko",
                    "page": str(page_int),
                    "perPage": str(self.PAGE_LIMIT),
                    "sort": "",
                    "filterRestrictedContent": "false",
                    "includeChannelContents": "",
                }
                headers = None

            resp = self.callRequestCookies("Get", url, params=params, headers=headers, redirects=True)
            if resp.status_code != 200:
                return [], False

            body = resp.json()
            raw_list = body.get("data", {}).get("data", []) if vType in ("home", "tv", "movies") else body.get("data", [])
            for entry in raw_list:
                seasons = ",".join(str(s) for s in entry["seasonList"]) if entry.get("seasonList") else ""
                genres = [tag.get("tag") for tag in entry.get("tags", [])]
                items.append({
                    "id": entry.get("id"),
                    "title": entry.get("title"),
                    "thumbnail": self._extract_images_v1(entry.get("images")),
                    "mpaa": entry.get("age_rating"),
                    "duration": entry.get("running_time"),
                    "asis": entry.get("as"),
                    "badge": self._extract_badge_text(entry),
                    "year": (entry.get("meta") or {}).get("releaseYear"),
                    "seasonList": seasons,
                    "genreList": genres,
                })
            if (body.get("pagination") or {}).get("totalPages", 0) > page_int:
                has_more = True
        except Exception as exc:
            print(exc)
            return [], False
        return items, has_more

    def Get_Episode_List(self, programId, season, page=1, orderby="asc"):
        episodes = []
        has_more = False
        try:
            url = "{}/api-discover/v2/discover/titles/{}/episodes".format(self.API_DOMAIN, programId)
            params = {
                "titleId": programId,
                "seasonRange": "{}~{}".format(season, season),
                "perPage": str(self.PAGE_LIMIT),
                "includeChannelContents": "false",
                "locale": "ko",
                "page": str(page),
                "platform": "WEBCLIENT",
                "sort": "true",
                "overrideSortOrder": orderby,
            }
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return [], False

            body = resp.json()
            for entry in body.get("data", []):
                images = entry.get("images") or {}
                story = (images["story-art"]["url"] + "?imwidth=600") if "story-art" in images else ""
                genres = [tag.get("tag") for tag in entry.get("tags", [])]
                episodes.append({
                    "id": entry.get("id"),
                    "title": entry.get("title"),
                    "thumbnail": {"thumb": story, "fanart": story},
                    "mpaa": entry.get("age_rating"),
                    "duration": entry.get("running_time"),
                    "asis": entry.get("as"),
                    "year": (entry.get("meta") or {}).get("releaseYear"),
                    "episode": entry.get("episode"),
                    "genreList": genres,
                    "desc": entry.get("description"),
                })
            if (body.get("pagination") or {}).get("totalPages", 0) > page:
                has_more = True
        except Exception as exc:
            print(exc)
            return [], False
        return episodes, has_more

    def Get_vInfo(self, titleId):
        try:
            url = "{}/api-discover/v1/discover/titles/{}".format(self.API_DOMAIN, titleId)
            params = {"platform": "WEBCLIENT", "locale": "ko", "filterRestrictedContent": "false"}
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return {}
            data = resp.json().get("data") or {}
            seasons = ",".join(str(s) for s in data["seasonList"]) if data.get("seasonList") else ""
            return {
                "age_rating": data.get("age_rating"),
                "asset_id": data.get("asset_id"),
                "availability": data.get("availability"),
                "deal_id": data.get("deal_id"),
                "downloadable": "true" if data.get("downloadable") else "false",
                "region": data.get("region"),
                "streamable": "true" if data.get("streamable") else "false",
                "asis": data.get("as"),
                "seasonList": seasons,
            }
        except Exception as exc:
            print(exc)
            return {}

    def Get_eInfo(self, eventId):
        try:
            url = "{}/api-discover/v1/discover/events/{}".format(self.API_DOMAIN, eventId)
            params = {"locale": "ko", "platform": "WEBCLIENT", "includeSportsChannelContents": "true"}
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return {}
            data = resp.json().get("data") or {}
            return {
                "asset_id": data.get("asset_id"),
                "deal_id": data.get("deal_id"),
                "region": data.get("region"),
                "streamable": "true" if data.get("streamable") else "false",
            }
        except Exception as exc:
            print(exc)
            return {}

    # ------------------------------------------------------------------
    # 재생 URL 및 Widevine 라이선스 URL 조회
    # ------------------------------------------------------------------

    @staticmethod
    def _pick_vod_source(sources):
        """DASH(Widevine) 우선, HLS(Widevine) 차선으로 스트림 소스를 선택한다."""
        checks = (
            ("application/dash+xml", False),
            ("application/x-mpegURL", False),
            ("application/dash+xml", True),
            ("application/x-mpegURL", True),
        )
        for mime_type, allow_codecs in checks:
            for src in sources:
                if "key_systems" not in src:
                    continue
                if allow_codecs != ("codecs" in src):
                    continue
                key_systems = src.get("key_systems") or {}
                url = src.get("src") or ""
                if (
                    src.get("type") == mime_type
                    and "com.widevine.alpha" in key_systems
                    and url.startswith("https://")
                ):
                    return url, key_systems["com.widevine.alpha"].get("license_url", "")
        return "", ""

    @staticmethod
    def _pick_live_source(sources):
        for mime_type in ("application/dash+xml", "application/x-mpegURL"):
            for src in sources:
                key_systems = src.get("key_systems") or {}
                url = src.get("src") or ""
                if (
                    src.get("type") == mime_type
                    and "com.widevine.alpha" in key_systems
                    and url.startswith("https://")
                ):
                    return url, key_systems["com.widevine.alpha"].get("license_url", "")
        for mime_type in ("application/dash+xml", "application/x-mpegURL"):
            for src in sources:
                url = src.get("src") or ""
                if src.get("type") == mime_type and url.startswith("https://"):
                    return url, ""
        return "", ""

    @staticmethod
    def _extract_error_detail(resp):
        try:
            detail = resp.json().get("error", {}).get("detail")
            if detail:
                return detail
        except Exception:
            pass
        return "HTTP {}".format(resp.status_code)

    def GetBroadURL(self, titleId):
        try:
            if self.is_tv_mode():
                url = "{}/playback/v1/play/{}".format(TV_API_BASE, titleId)
                headers = {"x-force-raw": "true", "x-sessionid": self.generatePvId()}
                resp = self.callRequestCookies("Get", url, headers=headers, redirects=True)
            else:
                url = self.API_DOMAIN + "/api/playback/play"
                params = {"titleId": titleId}
                headers = {
                    "cookie": self.make_Cookies_Str(COOKIES_DEFAULT),
                    "x-app-version": self.x_app_version,
                    "x-device-id": self.CP["COOKIES"].get("device_id", ""),
                    "x-device-os-version": self.OS_VERSION,
                    "x-force-raw": "true",
                    "x-nr-session-id": self.CP["COOKIES"].get("session_web_id", ""),
                    "x-pcid": self.CP["COOKIES"].get("PCID", ""),
                    "x-platform": "web",
                    "x-profileId": self.CP["SESSION"].get("profileId", ""),
                    "x-profileType": "standard",
                    "x-sessionid": self.generatePvId(),
                }
                resp = self.callRequestCookies("Get", url, params=params, headers=headers, redirects=True)

            if resp.status_code != 200:
                return "", self._extract_error_detail(resp)
            sources = resp.json().get("data", {}).get("raw", {}).get("sources", [])
            return self._pick_vod_source(sources)
        except Exception as exc:
            print(exc)
            return "", ""

    def GetEventURL(self, eventId, asis):
        try:
            if self.is_tv_mode():
                url = "{}/playback/v1/play/{}".format(TV_API_BASE, eventId)
                params = {"titleType": asis}
                headers = {"x-force-raw": "true", "x-sessionid": self.generatePvId()}
                resp = self.callRequestCookies("Get", url, params=params, headers=headers, redirects=True)
            else:
                info = self.Get_eInfo(eventId)
                if not info:
                    return "", ""
                url = self.API_DOMAIN + "/api/playback/play"
                params = {"titleId": eventId, "titleType": asis}
                headers = {
                    "x-force-raw": "true",
                    "x-pcid": self.CP["COOKIES"].get("PCID", ""),
                    "x-platform": "web",
                    "x-profileId": self.CP["SESSION"].get("profileId", ""),
                    "x-profileType": "standard",
                    "x-title-age-rating": "undefined",
                    "x-title-availability": "undefined",
                    "x-title-downloadable": "undefined",
                    "x-title-brightcove-id": info.get("asset_id"),
                    "x-title-deal-id": info.get("deal_id"),
                    "x-title-region": info.get("region"),
                    "x-title-streamable": info.get("streamable"),
                }
                resp = self.callRequestCookies(
                    "Get", url, params=params, headers=headers, cookies=self.make_CP_DefaultCookies(), redirects=True
                )

            if resp.status_code != 200:
                return "", self._extract_error_detail(resp)
            sources = resp.json().get("data", {}).get("raw", {}).get("sources", [])
            for src in sources:
                src_url = src.get("src") or ""
                if src.get("type") == "application/dash+xml" and src_url.startswith("https://"):
                    key_systems = src.get("key_systems") or {}
                    lic = key_systems.get("com.widevine.alpha", {}).get("license_url", "")
                    return src_url, lic
            return "", ""
        except Exception as exc:
            print(exc)
            return "", ""

    def GetEventURL_Live(self, eventId, asis):
        try:
            if self.is_tv_mode():
                url = "{}/playback/v1/play/{}".format(TV_API_BASE, eventId)
                params = {"titleType": asis}
                headers = {"x-force-raw": "true", "x-sessionid": self.generatePvId()}
                resp = self.callRequestCookies("Get", url, params=params, headers=headers, redirects=True)
            else:
                info = self.Get_eInfo(eventId)
                if not info:
                    return "", ""
                url = self.API_DOMAIN + "/api/playback/play"
                params = {"titleId": eventId, "titleType": asis}
                headers = {
                    "x-force-raw": "true",
                    "x-pcid": self.CP["COOKIES"].get("PCID", ""),
                    "x-platform": "web",
                    "x-profileId": self.CP["SESSION"].get("profileId", ""),
                    "x-profileType": "standard",
                    "x-title-age-rating": "undefined",
                    "x-title-availability": "undefined",
                    "x-title-brightcove-id": info.get("asset_id"),
                    "x-title-deal-id": info.get("deal_id"),
                    "x-title-downloadable": "undefined",
                    "x-title-region": info.get("region"),
                    "x-title-streamable": info.get("streamable"),
                }
                resp = self.callRequestCookies(
                    "Get", url, params=params, headers=headers, cookies=self.make_CP_DefaultCookies(), redirects=True
                )

            if resp.status_code != 200:
                return "", self._extract_error_detail(resp)
            sources = resp.json().get("data", {}).get("raw", {}).get("sources", [])
            return self._pick_live_source(sources)
        except Exception as exc:
            print(exc)
            return "", ""

    # ------------------------------------------------------------------
    # 테마 / 라이브 이벤트 / 검색 / 북마크
    # ------------------------------------------------------------------

    def Get_Theme_GroupList(self, vType):
        result = []
        try:
            url = self.API_DOMAIN + "/api-discover/v3/discover/feed"
            params = {
                "platform": "WEBCLIENT",
                "region": "KR",
                "locale": "ko",
                "page": "1",
                "perPage": str(self.PAGE_LIMIT),
                "filterRestrictedContent": "false",
                "preferRecoFeed": "true",
                "preferMultiHeroMixedContentRow": "true",
                "shouldIncludeTVOD": "true",
                "category": vType,
                "profile": self.CP["SESSION"].get("profileId", ""),
            }
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return []
            for row in resp.json().get("data", []):
                if row.get("type") == "Title-Rails-Curation":
                    preview = ""
                    for idx, item in enumerate(row.get("data", [])):
                        if idx >= 7:
                            preview += "..."
                            break
                        preview += item.get("title", "") + "\n"
                    result.append({
                        "collectionId": row.get("obj_id"),
                        "title": row.get("row_name"),
                        "category": row.get("category"),
                        "pre_title": preview,
                    })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Get_Event_GroupList(self):
        result = []
        try:
            url = self.API_DOMAIN + "/api-discover/v3/discover/feed"
            params = {
                "category": "LIVE",
                "platform": "WEBCLIENT",
                "region": "KR",
                "locale": "ko",
                "page": "1",
                "perPage": 7,
                "filterRestrictedContent": "false",
                "preferRecoFeed": "true",
                "preferMultiHeroMixedContentRow": "true",
                "shouldIncludeTVOD": "true",
                "includeChannelContents": "false",
            }
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return []
            for row in resp.json().get("data", []):
                if (row.get("row_name") or "").strip():
                    preview = ""
                    for idx, item in enumerate(row.get("data", [])):
                        if idx >= 7:
                            preview += "..."
                            break
                        preview += item.get("title", "") + "\n"
                    result.append({
                        "collectionId": row.get("obj_id"),
                        "title": row.get("row_name"),
                        "category": row.get("type"),
                        "pre_title": preview,
                    })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Get_Event_GameList(self, collectionId):
        result = []
        try:
            url = self.API_DOMAIN + "/api-discover/v3/discover/feed"
            params = {
                "category": "LIVE",
                "platform": "WEBCLIENT",
                "region": "KR",
                "locale": "ko",
                "page": "1",
                "perPage": 7,
                "filterRestrictedContent": "false",
                "preferRecoFeed": "true",
                "preferMultiHeroMixedContentRow": "true",
                "shouldIncludeTVOD": "true",
                "includeChannelContents": "false",
            }
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return []
            for row in resp.json().get("data", []):
                if row.get("obj_id") == collectionId:
                    for item in row.get("data", []):
                        imgs = item.get("images") or {}
                        result.append({
                            "id": item.get("id"),
                            "title": item.get("title"),
                            "thumbnail": {
                                "poster": (imgs["poster_url"] + "?imwidth=350") if "poster_url" in imgs else "",
                                "thumb": (imgs["story_art_url"] + "?imwidth=600") if "story_art_url" in imgs else "",
                                "fanart": (imgs["hero_url"] + "?imwidth=600") if "hero_url" in imgs else "",
                            },
                            "asis": item.get("type"),
                            "starttm": self.convert_TimeStr(item.get("startAt")),
                        })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Get_Event_List(self, gameId):
        result = []
        try:
            url = "{}/api-discover/v1/discover/events/{}".format(self.API_DOMAIN, gameId)
            params = {"platform": "WEBCLIENT", "locale": "ko", "filterRestrictedContent": "false"}
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return []
            data = resp.json().get("data") or {}
            end_at = (data.get("end_at") or "")[:19].replace("-", "").replace(":", "").replace("T", "")
            now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S")
            if end_at and int(now_utc) < int(end_at):
                imgs = self._extract_images_v1(data.get("images"))
                result.append({
                    "id": data.get("id"),
                    "title": data.get("title"),
                    "thumbnail": {"poster": imgs["poster"], "thumb": imgs["thumb"], "fanart": imgs["fanart"]},
                    "duration": data.get("running_time"),
                    "asis": data.get("type"),
                    "starttm": self.convert_TimeStr(data.get("start_at")),
                })
        except Exception as exc:
            print(exc)
            return []

        try:
            url = "{}/api-discover/v1/discover/events/{}/related".format(self.API_DOMAIN, gameId)
            params = {
                "locale": "ko",
                "page": "1",
                "perPage": "25",
                "platform": "WEBCLIENT",
                "currentPageTracking": "page_discover_title_detail",
            }
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return result
            for item in resp.json().get("data", {}).get("data", []):
                imgs = self._extract_images_v1(item.get("images"))
                result.append({
                    "id": item.get("id"),
                    "title": item.get("title"),
                    "thumbnail": {"poster": imgs["poster"], "thumb": imgs["thumb"], "fanart": imgs["fanart"]},
                    "duration": item.get("running_time"),
                    "asis": item.get("type"),
                })
        except Exception as exc:
            print(exc)
        return result

    def Get_Search_List(self, search_key, page_int):
        items = []
        has_more = False
        try:
            url = self.API_DOMAIN + "/api-discover/v3/search"
            params = {
                "query": search_key,
                "platform": "WEBCLIENT",
                "page": str(page_int),
                "perPage": "48",
                "filterSearchGroupTypes": "",
                "filterSearchGroupType": "TITLES-EVENT_LIVE-EVENT_CHANNELS",
                "includeChannelContents": "true",
                "includeSportsChannelContents": "true",
            }
            headers = {
                "x-pcid": self.CP["COOKIES"].get("PCID", ""),
                "x-profileid": self.CP["SESSION"].get("profileId", ""),
            }
            resp = self.callRequestCookies("Get", url, params=params, headers=headers, redirects=True)
            if resp.status_code != 200:
                return [], False

            body = resp.json()
            for entry in body.get("data", {}).get("contents", []):
                airing = entry.get("airing_date_friendly") or ""
                items.append({
                    "id": entry.get("id"),
                    "title": entry.get("title"),
                    "asis": entry.get("sub_type"),
                    "thumbnail": self._extract_images_flat(entry.get("images")),
                    "mpaa": entry.get("ageRatingLocalized"),
                    "duration": entry.get("running_time"),
                    "badge": self._extract_badge_text(entry, sep=" "),
                    "year": airing[8:12] if len(airing) >= 12 else "",
                })
        except Exception as exc:
            print(exc)
            return [], False
        return items, has_more

    def GetBookmarkInfo(self, videoid, vidtype):
        bookmark = {
            "indexinfo": {"ott": "coupang", "videoid": videoid, "vidtype": vidtype},
            "saveinfo": {
                "title": "",
                "subtitle": "",
                "thumbnail": {"poster": "", "thumb": "", "clearlogo": "", "icon": "", "banner": "", "fanart": ""},
                "infoLabels": {
                    "mediatype": vidtype, "title": "", "mpaa": "", "plot": "", "year": "",
                    "studio": "", "duration": 0, "cast": [], "director": [], "genre": [],
                    "premiered": "", "country": "",
                },
            },
        }
        url = "{}/api-discover/v1/discover/titles/{}".format(self.API_DOMAIN, videoid)
        resp = self.callRequestCookies("Get", url, params={"locale": "ko"}, redirects=True)
        if resp.status_code != 200:
            return {}

        data = resp.json().get("data") or {}
        title = data.get("title", "")
        year = (data.get("meta") or {}).get("releaseYear", "")
        save = bookmark["saveinfo"]
        info = save["infoLabels"]

        info["title"] = title
        save["title"] = "{}  ({})".format(title, year) if vidtype == "movie" else title
        info["mpaa"] = data.get("age_rating")
        info["plot"] = "{}\n\n{}".format(data.get("short_description", ""), data.get("description", ""))
        info["year"] = year
        if vidtype == "movie":
            info["duration"] = data.get("running_time")

        images = data.get("images") or {}
        poster = (images["poster"]["url"] + "?imwidth=350") if images.get("poster") else ""
        background = (images["background"]["url"] + "?imwidth=600") if images.get("background") else ""
        story = (images["story-art"]["url"] + "?imwidth=600") if images.get("story-art") else ""
        logo = (images["title-treatment"]["url"] + "?imwidth=300") if images.get("title-treatment") else ""

        save["thumbnail"]["poster"] = poster
        save["thumbnail"]["fanart"] = background or story
        save["thumbnail"]["thumb"] = story
        save["thumbnail"]["clearlogo"] = logo

        genres = [t.get("tag") for t in data.get("tags", [])]
        if genres:
            info["genre"] = genres

        cast = [p.get("name") for p in data.get("people", []) if p.get("role") == "CAST"]
        directors = [p.get("name") for p in data.get("people", []) if p.get("role") == "DIRECTOR"]
        if cast:
            info["cast"] = cast
        if directors:
            info["director"] = directors
        return bookmark

    # ------------------------------------------------------------------
    # 계정 서버 연동 (이어보기 / 찜한 콘텐츠)
    # ------------------------------------------------------------------

    def Get_Continue_Watching(self):
        """쿠팡플레이 계정의 시청 중인 콘텐츠(이어보기) 목록을 조회한다."""
        if not self.is_tv_mode():
            return []
        result = []
        try:
            url = TV_API_BASE + "/playlist/v1/playlists/watched"
            params = {
                "filterContentType": "ALL",
                "platform": "ANDROIDTV",
                "locale": "ko",
                "includeEventType": "true",
                "includeMetadata": "true",
                "includeParentContent": "true",
                "filterRestrictedContent": "false",
                "includeExpired": "false",
                "includeChannelContents": "true",
            }
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return []
            for entry in resp.json().get("data", []):
                meta = entry.get("data") or {}
                parent = entry.get("parent") or {}
                asis = meta.get("as") or meta.get("type") or entry.get("contentType") or ""
                item_id = meta.get("id") or entry.get("titleId") or ""
                if not item_id:
                    continue
                imgs = self._extract_images_v1(meta.get("images") or parent.get("images"))
                result.append({
                    "id": item_id,
                    "title": meta.get("title") or "",
                    "parentId": parent.get("id") or entry.get("parentId") or "",
                    "parentTitle": parent.get("title") or "",
                    "season": meta.get("season") or "",
                    "episode": meta.get("episode") or "",
                    "asis": asis,
                    "thumbnail": imgs,
                    "mpaa": meta.get("age_rating") or "",
                    "duration": entry.get("duration") or meta.get("running_time") or 0,
                    "lastPosition": entry.get("lastPosition") or 0,
                    "remaining": entry.get("friendlyRemainingTime") or "",
                    "desc": meta.get("description") or "",
                })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Get_My_List(self):
        """쿠팡플레이 계정의 찜한 콘텐츠(마이리스트) 목록을 조회한다."""
        if not self.is_tv_mode():
            return []
        result = []
        try:
            url = TV_API_BASE + "/playlist/v2/mylist"
            params = {
                "platform": "ANDROIDTV",
                "region": "KR",
                "locale": "ko",
                "page": "1",
                "perPage": "20",
            }
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code != 200:
                return []
            for entry in resp.json().get("data", []):
                meta = entry.get("data") or {}
                item_id = meta.get("id") or entry.get("titleId") or ""
                if not item_id:
                    continue
                asis = meta.get("as") or meta.get("type") or entry.get("contentType") or ""
                seasons = ",".join(str(s) for s in meta["seasonList"]) if meta.get("seasonList") else ""
                genres = [t.get("tag") for t in meta.get("tags", []) if isinstance(t, dict)]
                result.append({
                    "id": item_id,
                    "title": meta.get("title") or "",
                    "asis": asis,
                    "thumbnail": self._extract_images_v1(meta.get("images")),
                    "mpaa": meta.get("age_rating") or "",
                    "duration": meta.get("running_time") or 0,
                    "badge": self._extract_badge_text(meta),
                    "year": (meta.get("meta") or {}).get("releaseYear") or "",
                    "seasonList": seasons,
                    "genreList": genres,
                })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Get_Top20_List(self):
        """홈 피드에서 '이번 주 TOP 20' 레일을 동적으로 찾아 목록을 반환한다."""
        collection_id = "d28df39c-f11f-4640-8afd-23bcf7b101ca"
        try:
            url = TV_DISCOVER_BASE + "/v3/discover/feed" if self.is_tv_mode() else self.API_DOMAIN + "/api-discover/v3/discover/feed"
            params = {
                "platform": "ANDROIDTV" if self.is_tv_mode() else "WEBCLIENT",
                "region": "KR",
                "locale": "ko",
                "category": "ALL",
                "page": "1",
                "perPage": "15",
                "preferRecoFeed": "true",
            }
            resp = self.callRequestCookies("Get", url, params=params, redirects=True)
            if resp.status_code == 200:
                for row in resp.json().get("data", []):
                    row_name = row.get("row_name") or ""
                    if row.get("obj_id") and "TOP" in row_name.upper():
                        collection_id = row["obj_id"]
                        break
        except Exception as exc:
            print(exc)
        items, _ = self.Get_Category_List("ALL", collection_id, 1)
        return items[:20]

    # ------------------------------------------------------------------
    # 스포츠 / 패스
    # ------------------------------------------------------------------

    def Sports_Mainlist_League(self):
        result = []
        try:
            url = "{}/api-discover/v1/sports/leagues/pills".format(self.API_DOMAIN)
            params = {"platform": "WEBCLIENT", "useCircularLogo": "true"}
            resp = self.callRequestCookies("Get", url, params=params)
            if resp.status_code != 200:
                return []
            for item in resp.json().get("data", []):
                result.append({
                    "league_id": item["id"],
                    "league_name": item["name"],
                    "logoUrl": item["logoUrl"],
                })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Sports_League_FeedList(self, leagueID):
        result = []
        try:
            url = "{}/api-discover/v1/discover/sports/leagues/{}/feed".format(self.API_DOMAIN, leagueID)
            params = {"platform": "WEBCLIENT", "region": "KR", "locale": "ko", "includeSportsChannelContents": "true"}
            resp = self.callRequestCookies("Get", url, params=params)
            if resp.status_code != 200:
                return []
            for row in resp.json().get("data", {}).get("data", []):
                row_type = row.get("type")
                if row_type == "Calendar":
                    live_items = self.Sports_leagueHome_Livelist(leagueID)
                    if live_items:
                        result.append({
                            "row_name": "@ 예정 경기 @",
                            "preText": self.MakeText_FreeList(live_items, titleName="preTitle"),
                            "subMode": "SP_FEED_LIVE",
                            "image": live_items[0]["image"],
                        })
                elif row_type == "Live-Events-Curation":
                    top_items = self.Sports_LeagueHome_List(data=row, sType="top10")
                    if top_items:
                        result.append({
                            "row_name": row["row_name"],
                            "preText": self.MakeText_FreeList(top_items, titleName="title"),
                            "subMode": "SP_FEED_TOP10",
                            "image": top_items[0]["image"],
                        })
                elif row_type == "Live-Sports-Matches":
                    game_items = self.Sports_LeagueHome_List(data=row, sType="gameVod")
                    for game in game_items:
                        result.append({
                            "row_name": "{} <{}>".format(game["title"], game["startDate"]),
                            "preText": game["preText"],
                            "subMode": "SP_FEED_GAME",
                            "gameID": game["id"],
                            "image": game["image"],
                        })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Sports_League_VodList(self, subMode, leagueID, gameID):
        result = []
        try:
            if subMode == "SP_FEED_LIVE":
                for item in self.Sports_leagueHome_Livelist(leagueID):
                    result.append({
                        "id": item.get("event_id"),
                        "title": item.get("title"),
                        "image": item.get("image"),
                        "startDate": item.get("startDate"),
                        "subType": item.get("subType"),
                    })
            elif subMode in ("SP_FEED_TOP10", "SP_FEED_GAME"):
                url = "{}/api-discover/v1/discover/sports/leagues/{}/feed".format(self.API_DOMAIN, leagueID)
                params = {"platform": "WEBCLIENT", "region": "KR", "locale": "ko", "includeSportsChannelContents": "true"}
                resp = self.callRequestCookies("Get", url, params=params)
                if resp.status_code != 200:
                    return []
                for row in resp.json().get("data", {}).get("data", []):
                    if row.get("type") == "Live-Events-Curation" and subMode == "SP_FEED_TOP10":
                        for item in self.Sports_LeagueHome_List(data=row, sType="top10"):
                            result.append({
                                "id": item.get("id"),
                                "title": item.get("title"),
                                "image": item.get("image"),
                                "startDate": item.get("startDate"),
                                "subType": item.get("subType"),
                                "running_time": item.get("running_time"),
                            })
                    elif row.get("type") == "Live-Sports-Matches" and subMode == "SP_FEED_GAME":
                        for game in row.get("data", []):
                            if gameID == game.get("id"):
                                for item in self.Sports_LeagueHome_SubVods(data=game):
                                    result.append({
                                        "id": item.get("id"),
                                        "title": item.get("title"),
                                        "image": item.get("image"),
                                        "subType": item.get("subType"),
                                        "running_time": item.get("running_time"),
                                    })
                                break
        except Exception as exc:
            print(exc)
            return []
        return result

    def Sports_LeagueHome_List(self, data, sType=""):
        result = []
        try:
            if sType == "top10":
                for item in data.get("data", []):
                    result.append({
                        "id": item["id"],
                        "title": item["title"],
                        "subType": "패스" if "channels" in item else "",
                        "image": item["images"]["story_art_url"],
                        "running_time": item["running_time"],
                        "startDate": self.convert_DateStr(item["startAt"]),
                    })
            elif sType == "gameVod":
                for item in data.get("data", []):
                    participants = item["participants"]
                    title = (
                        "{} vs {}".format(participants[0]["name"], participants[1]["name"])
                        if len(participants) >= 2
                        else participants[0]["name"]
                    )
                    sub_vods = self.Sports_LeagueHome_SubVods(item)
                    result.append({
                        "id": item["id"],
                        "title": title,
                        "startDate": self.convert_DateStr(item["startsAt"]),
                        "preText": self.MakeText_FreeList(sub_vods, titleName="title"),
                        "image": sub_vods[0]["image"] if sub_vods else "",
                    })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Sports_LeagueHome_SubVods(self, data):
        result = []
        try:
            for item in data.get("highlights", []):
                result.append({
                    "id": item["id"],
                    "title": item["title"],
                    "image": item["images"]["story-art"]["url"],
                    "subType": "패스" if "channels" in item else "",
                    "running_time": item["running_time"],
                })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Sports_leagueHome_Livelist(self, leagueID):
        result = []
        try:
            url = "{}/api-discover/v1/sports/curated-schedule/events".format(self.API_DOMAIN)
            params = {
                "league_id": leagueID,
                "region": "KR",
                "locale": "ko",
                "scope": "live-upcoming",
                "includeHighlights": "false",
                "includeSportsChannelContents": "true",
            }
            headers = {
                "x-pcid": self.CP["COOKIES"].get("PCID", ""),
                "x-profileid": self.CP["SESSION"].get("profileId", ""),
                "x-platform": "WEBCLIENT",
            }
            resp = self.callRequestCookies("Get", url, params=params, headers=headers)
            if resp.status_code != 200:
                return []
            for item in resp.json().get("data", []):
                teams = item["teams"]
                title = (
                    "{} vs {}".format(teams[0]["name"], teams[1]["name"])
                    if len(teams) >= 2
                    else teams[0]["name"]
                )
                image = (item.get("images") or {}).get("story_art_url", "")
                start_str = self.convert_TimeStr(item["start_at"])
                result.append({
                    "event_id": item["event_id"],
                    "title": title,
                    "startDate": start_str,
                    "image": image,
                    "preTitle": "{} <{}>".format(title, start_str),
                    "subType": "패스" if "channels" in item else "",
                })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Sports_MultiHero_LiveList(self):
        result = []
        try:
            url = "{}/api-discover/v1/sports/feed".format(self.API_DOMAIN)
            params = {
                "platform": "WEBCLIENT",
                "region": "KR",
                "locale": "ko",
                "filterRestrictedContent": "false",
                "preferRecoFeed": "true",
                "preferMultiHeroMixedContentRow": "true",
                "category": "LIVE",
                "perPage": "7",
                "allowOtherRailsAboveHero": "true",
                "includeSportsChannelContents": "true",
                "page": "1",
            }
            resp = self.callRequestCookies("Get", url, params=params)
            if resp.status_code != 200:
                return []
            for row in resp.json().get("data", []):
                if row.get("type") == "Multi-Hero-Live-Event-Curation":
                    for item in row.get("data", []):
                        start_str = self.convert_TimeStr(item["startAt"])
                        imgs = item.get("images") or {}
                        image = imgs.get("hero_url") or imgs.get("sports_hero_mobile_url") or ""
                        result.append({
                            "id": item["id"],
                            "title": item["title"],
                            "startDate": start_str,
                            "image": image,
                            "preTitle": "{} <{}>".format(item["title"], start_str),
                            "subType": "패스" if "channels" in item else "",
                        })
                    break
        except Exception as exc:
            print(exc)
            return []
        return result

    def Sports_Season_Group(self, leagueID):
        result = []
        try:
            url = "{}/api-discover/v1/discover/sports/leagues/{}/filters".format(self.API_DOMAIN, leagueID)
            params = {"platform": "WEBCLIENT", "locale": "ko", "includeSportsChannelContents": "true"}
            headers = {
                "x-pcid": self.CP["COOKIES"].get("PCID", ""),
                "x-profileid": self.CP["SESSION"].get("profileId", ""),
                "x-platform": "WEBCLIENT",
            }
            resp = self.callRequestCookies("Get", url, params=params, headers=headers)
            if resp.status_code != 200:
                return []
            for entry in resp.json().get("data", []):
                stages = [{"title": s["name"]} for s in entry.get("stages", [])]
                result.append({
                    "season": entry["season"],
                    "preText": self.MakeText_FreeList(stages, titleName="title"),
                })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Sports_Season_GameList(self, leagueID, seasonID, page=1):
        result = []
        try:
            url = "{}/api-discover/v2/sports/leagues/{}/schedule/previous".format(self.API_DOMAIN, leagueID)
            params = {
                "seasons": seasonID,
                "stageIds": "",
                "teamIds": "",
                "platform": "WEBCLIENT",
                "locale": "ko",
                "region": "KR",
                "perPage": "10",
                "includeSportsChannelContents": "true",
                "page": str(page),
            }
            headers = {
                "x-pcid": self.CP["COOKIES"].get("PCID", ""),
                "x-profileid": self.CP["SESSION"].get("profileId", ""),
                "x-platform": "WEBCLIENT",
            }
            resp = self.callRequestCookies("Get", url, params=params, headers=headers)
            if resp.status_code != 200:
                return []
            for item in resp.json().get("data", []):
                participants = item["participants"]
                title = (
                    "{} vs {}".format(participants[0]["name"], participants[1]["name"])
                    if len(participants) >= 2
                    else participants[0]["name"]
                )
                sub_vods = self.Sports_LeagueHome_SubVods(item)
                result.append({
                    "id": item["id"],
                    "title": title,
                    "startDate": self.convert_DateStr(item["startsAt"]),
                    "preText": self.MakeText_FreeList(sub_vods, titleName="title"),
                    "image": sub_vods[0]["image"] if sub_vods else "",
                })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Sports_Season_GameVod(self, leagueID, seasonID, page, gameID):
        result = []
        try:
            url = "{}/api-discover/v2/sports/leagues/{}/schedule/previous".format(self.API_DOMAIN, leagueID)
            params = {
                "seasons": seasonID,
                "stageIds": "",
                "teamIds": "",
                "platform": "WEBCLIENT",
                "locale": "ko",
                "region": "KR",
                "perPage": "10",
                "includeSportsChannelContents": "true",
                "page": str(page),
            }
            headers = {
                "x-pcid": self.CP["COOKIES"].get("PCID", ""),
                "x-profileid": self.CP["SESSION"].get("profileId", ""),
                "x-platform": "WEBCLIENT",
            }
            resp = self.callRequestCookies("Get", url, params=params, headers=headers)
            if resp.status_code != 200:
                return []
            for item in resp.json().get("data", []):
                if gameID == item["id"]:
                    for sub in self.Sports_LeagueHome_SubVods(item):
                        result.append({
                            "id": sub.get("id"),
                            "title": sub.get("title"),
                            "image": sub.get("image"),
                            "subType": sub.get("subType"),
                            "running_time": sub.get("running_time"),
                        })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Get_Pass_GroupList(self, collectionId):
        result = []
        try:
            url = "{}/api-discover/v2/discover/channels/{}/feed".format(self.API_DOMAIN, collectionId)
            params = {
                "platform": "WEBCLIENT",
                "region": "KR",
                "locale": "ko",
                "page": "1",
                "perPage": str(self.PAGE_LIMIT),
                "filterRestrictedContent": "false",
                "preferRecoFeed": "true",
                "preferMultiHeroMixedContentRow": "true",
                "shouldIncludeTVOD": "true",
                "category": "ALL",
            }
            resp = self.callRequestCookies("Get", url, params=params)
            if resp.status_code != 200:
                return []
            for row in resp.json().get("data", []):
                if row.get("row_name") and row.get("obj_id"):
                    result.append({
                        "obj_id": row["obj_id"],
                        "title": row["row_name"],
                        "preText": self.MakeText_FreeList(row.get("data", []), titleName="title"),
                    })
        except Exception as exc:
            print(exc)
            return []
        return result

    def Get_Pass_VodList(self, collectionId, obj_id):
        result = []
        try:
            url = "{}/api-discover/v2/discover/channels/{}/feed".format(self.API_DOMAIN, collectionId)
            params = {
                "platform": "WEBCLIENT",
                "region": "KR",
                "locale": "ko",
                "page": "1",
                "perPage": str(self.PAGE_LIMIT),
                "filterRestrictedContent": "false",
                "preferRecoFeed": "true",
                "preferMultiHeroMixedContentRow": "true",
                "shouldIncludeTVOD": "true",
                "category": "ALL",
            }
            resp = self.callRequestCookies("Get", url, params=params)
            if resp.status_code != 200:
                return []
            for row in resp.json().get("data", []):
                if row.get("obj_id") == obj_id:
                    for item in row.get("data", []):
                        seasons = ",".join(str(s) for s in item["seasonList"]) if item.get("seasonList") else ""
                        genres = [t.get("tag") for t in item.get("tags", [])]
                        result.append({
                            "id": item.get("id"),
                            "title": item.get("title"),
                            "thumbnail": self._extract_images_flat(item.get("images")),
                            "mpaa": item.get("ageRating"),
                            "duration": item.get("running_time"),
                            "sub_type": item.get("sub_type"),
                            "badge": self._extract_badge_text(item),
                            "year": item.get("releaseYear"),
                            "seasonList": seasons,
                            "genreList": genres,
                        })
                    break
        except Exception as exc:
            print(exc)
            return []
        return result
