# -*- coding: utf-8 -*-
"""CoupangPlay MINI Kodi 애드온 진입점."""

import os
import sys
import urllib.parse

import xbmcaddon
import xbmcvfs

ADDON_DIR = xbmcvfs.translatePath(xbmcaddon.Addon().getAddonInfo("path"))
LIB_DIR = os.path.join(ADDON_DIR, "resources", "lib")
if LIB_DIR not in sys.path:
    sys.path.append(LIB_DIR)

from coupangRun import CoupangRun  # noqa: E402


def get_params():
    parsed = urllib.parse.parse_qs(sys.argv[2][1:])
    return {key: values[0] for key, values in parsed.items() if values}


if __name__ == "__main__":
    runner = CoupangRun(sys.argv[0], int(sys.argv[1]), get_params())
    runner.coupang_main()
