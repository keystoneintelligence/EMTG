"""Opt-in wx smoke driver, run by test_peatsa.py in a separate desktop process."""
import json
import os
from pathlib import Path
import runpy
import sys
import time
import traceback
from urllib.request import Request, urlopen
import webbrowser

import wx

sys.path.insert(0, str(Path.cwd()))
mission, output = map(Path, sys.argv[1:])
messages = []
urls = []
passed = False


class Selection:
    """Supply the user's picker answers while keeping the real File menu and editor."""
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def Destroy(self):
        pass

    def ShowModal(self):
        return wx.ID_OK

    def GetDirectory(self):
        return str(mission.parent)

    def GetFilename(self):
        return mission.name

    def GetPath(self):
        return str(output)

    def GetSelection(self):
        return 0


def wait_for(predicate):
    deadline = time.monotonic() + 45
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError(messages)
        wx.YieldIfNeeded()
        time.sleep(0.05)


def request(path, data=None):
    origin, token = urls[-1].rsplit("/", 1)
    body = None if data is None else json.dumps(data).encode()
    with urlopen(Request(origin + path, body, {"Origin": origin, "X-PEATSA": token}), timeout=5) as response:
        return json.load(response)


def drive():
    global passed
    frame = wx.GetTopLevelWindows()[0]
    try:
        frame.Hide()
        frame.OpenFile(None)
        assert frame.mode == "options"
        item, = [i for i in frame.fileMenu.GetMenuItems() if "PEATSA" in i.GetItemLabelText()]

        def launch():
            assert frame.ProcessWindowEvent(wx.CommandEvent(wx.EVT_MENU.typeId, item.GetId()))

        frame.emtgpath = ""
        launch()
        assert "EMTG_path" in messages.pop()
        frame.emtgpath = os.environ["PEATSA_EMTG"]
        # Unsaved edits must not change the study or its input paths.
        frame.missionoptions.HardwarePath = "invalid"
        output.mkdir()
        marker = output / "unrelated.txt"
        marker.write_text("keep")
        launch()
        wait_for(lambda: messages)
        assert "empty folder" in messages.pop() and marker.read_text() == "keep"
        marker.unlink()
        settings = dict(workers=1, rounds=1, policy="best",
                        grid=[dict(name="MO.launch_window_open_date", values="61041,61071", distance="30.1")])
        for state in ("Ready", "Saved"):
            launch()
            wait_for(lambda: messages or urls)
            assert not messages, messages
            assert b"Trade space" in urlopen(urls[-1], timeout=5).read()
            status = request("/status")
            assert status["state"] == state and status["editable"]
            if state == "Saved":
                assert status["grid"] == settings["grid"] and len(status["rows"]) == 2
            request("/start", settings)
            wait_for(lambda: request("/status")["state"] != "Running")
            result = request("/status")
            assert result["state"] == "Complete", result["error"]
            folders = [r["folder"] for r in result["rows"]]
            assert len(folders) == 2
            if state == "Saved":
                assert folders == previous
            previous = folders
            request("/close", {})
            urls.clear()
        passed = True
    except Exception:
        traceback.print_exc()
    finally:
        if urls:
            request("/close", {})
        frame.Destroy()


class Application(wx.App):
    def OnInit(self):
        wx.CallAfter(drive)
        return True


wx.App = Application
wx.DirDialog = wx.FileDialog = wx.SingleChoiceDialog = Selection
wx.MessageBox = lambda message, *args, **kwargs: messages.append(message)
webbrowser.open = lambda url: urls.append(url) or True
runpy.run_path("PyEMTG.py", run_name="__main__")
assert passed, messages
