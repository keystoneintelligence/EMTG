import MissionOptions as MO
import Mission
import Universe
import BodyPicker
import Archive
import ArchivePanel
import NSGAIIpopulation
import NSGAIIpanel
import numpy as np
import OptionsNotebook
import MissionPanel
import webbrowser
import os
import subprocess
import platform
import wx
import wx.adv
import copy

class PyEMTG_interface(wx.Frame):
    
    def __init__(self, *args, **kwargs):
        super(PyEMTG_interface, self).__init__(*args, **kwargs)

        
        self.homedir = os.path.dirname(__file__)
        self.emtgpath = ''
        self.filename = ''
        self.dirname = ''
        self.mode = ''
        self.de_file = ''
        self.leapseconds_file = ''
        
        self.default_universe_path = ""

        self.read_PyEMTG_options_file()
        
        icon = wx.Icon("clemonaut.ico", wx.BITMAP_TYPE_ICO)
        self.SetIcon(icon)

        self.initialize_GUI()
        self.Maximize()

    def read_PyEMTG_options_file(self):
        input_file_name = os.path.join(self.homedir, "PyEMTG.options")
        self.default_thruster_file = " "
        self.default_small_bodies_file = None
        if os.path.isfile(input_file_name):
            inputfile = open(input_file_name, "r")
        else:
            print("Unable to open", input_file_name, "EMTG Error")
            return

        for line in inputfile:
            linecell = line.split(' ')

            if linecell[0] == "EMTG_path":
                self.emtgpath = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.emtgpath += ' ' + term
                self.emtgpath = self.emtgpath.strip('\n')

            elif linecell[0] == "default_universe_path":
                self.default_universe_path = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.default_universe_path += ' ' + term
                self.default_universe_path = self.default_universe_path.strip('\n')

            elif linecell[0] == "de_file":
                self.de_file = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.de_file += ' ' + term
                self.de_file = self.de_file.strip('\n')                

            elif linecell[0] == "leapseconds_file":
                self.leapseconds_file = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.leapseconds_file += ' ' + term
                self.leapseconds_file = self.leapseconds_file.strip('\n')

            elif linecell[0] == "default_small_bodies_file":
                self.default_small_bodies_file = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.default_small_bodies_file += ' ' + term
                self.default_small_bodies_file = self.default_small_bodies_file.strip('\n')

            elif linecell[0] == "default_HardwarePath":
                self.default_HardwarePath = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.default_HardwarePath += ' ' + term
                self.default_HardwarePath = self.default_HardwarePath.strip('\n')

            elif linecell[0] == "default_ThrottleTableFile":
                self.default_ThrottleTableFile = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.default_ThrottleTableFile += ' ' + term
                self.default_ThrottleTableFile = self.default_ThrottleTableFile.strip('\n')
                            
            elif linecell[0] == "default_LaunchVehicleLibraryFile":
                self.default_LaunchVehicleLibraryFile = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.default_LaunchVehicleLibraryFile += ' ' + term
                self.default_LaunchVehicleLibraryFile = self.default_LaunchVehicleLibraryFile.strip('\n')
                            
            elif linecell[0] == "default_PowerSystemsLibraryFile":
                self.default_PowerSystemsLibraryFile = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.default_PowerSystemsLibraryFile += ' ' + term
                self.default_PowerSystemsLibraryFile = self.default_PowerSystemsLibraryFile.strip('\n')
                            
            elif linecell[0] == "default_PropulsionSystemsLibraryFile":
                self.default_PropulsionSystemsLibraryFile = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.default_PropulsionSystemsLibraryFile += ' ' + term
                self.default_PropulsionSystemsLibraryFile = self.default_PropulsionSystemsLibraryFile.strip('\n')
                            
            elif linecell[0] == "default_SpacecraftOptionsFile":
                self.default_SpacecraftOptionsFile = linecell[1]
                if len(linecell) > 2:
                    for term in linecell[2:]:
                        self.default_SpacecraftOptionsFile += ' ' + term
                self.default_SpacecraftOptionsFile = self.default_SpacecraftOptionsFile.strip('\n')

        inputfile.close()
    
    def reset_file_menu(self):
        self.menubar = wx.MenuBar()
        self.fileMenu = wx.Menu()
        
        newMenu = wx.Menu()
        fnewmission = newMenu.Append(wx.ID_NEW, '&Mission\tCtrl+m')
        
        self.fileMenu.Append(wx.ID_ANY, '&New', newMenu)
        fopen = self.fileMenu.Append(wx.ID_OPEN, '&Open\tCtrl+o')
        fsave = self.fileMenu.Append(wx.ID_SAVE, '&Save\tCtrl+s')
        self.fileMenu.AppendSeparator()
        frun = self.fileMenu.Append(wx.ID_ANY, '&Run\tCtrl+r')
        peatsa = self.fileMenu.Append(wx.ID_ANY, 'Open &PEATSA trade studies…')
        self.Bind(wx.EVT_MENU, self.OnPEATSA, peatsa)
        self.fileMenu.AppendSeparator()
        fedit = self.fileMenu.Append(wx.ID_EDIT, 'Open file in &Editor\tCtrl+e')        
        self.fileMenu.AppendSeparator()
        fexit = self.fileMenu.Append(wx.ID_EXIT, 'E&xit\tCtrl+q')
        self.menubar.Append(self.fileMenu, '&File')
        self.SetMenuBar(self.menubar)
        
        self.Bind(wx.EVT_MENU, self.OnNewMission, fnewmission, id=wx.ID_NEW)

        self.Bind(wx.EVT_MENU, self.OnOpen, fopen, id=wx.ID_OPEN)
        self.Bind(wx.EVT_MENU, self.OnSave, fsave, id=wx.ID_SAVE)
        
        self.Bind(wx.EVT_MENU, self.OnRun, frun, id=wx.ID_ANY)

        self.Bind(wx.EVT_MENU, self.OnEdit, fedit, id=wx.ID_EDIT)
        
        self.Bind(wx.EVT_MENU, self.OnExit, fexit, id=wx.ID_EXIT)
        self.Bind(wx.EVT_CLOSE, self.OnExit)

        self.Bind(wx.EVT_SIZE, self.OnResize)
        self.Bind(wx.EVT_MAXIMIZE, self.OnResize)
                        
    def initialize_GUI(self):
        import random

        self.reset_file_menu()
        
        #Disable various menu options at program start
        self.fileMenu.Enable(wx.ID_SAVE, False)
        self.fileMenu.Enable(wx.ID_EDIT, False)
        
        #Otherwise load welcome message
        messages = "Welcome to EMTG! \n\nOpen the default mission to get started, from File -> New -> Mission \n\nOr open an existing EMTG options file (.emtgopt) or EMTG output file (.emtg)."

        self.lblWelcome = wx.StaticText(self, -1, messages, style = wx.ALIGN_CENTER) #(self, -1, random.choice(messages), style = wx.ALIGN_CENTER)
        font = self.GetFont()
        font.SetPointSize(20)
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        self.lblWelcome.SetFont(font)

        sizer = wx.BoxSizer(wx.HORIZONTAL)
        sizer.Add(self.lblWelcome, 1, flag = wx.CENTER)
        self.SetSizer(sizer)

        self.SetTitle("EMTG Python Interface")

        self.Show()

    def OnResize(self, e):
        self.Layout()
        MySize = self.GetClientSize()
        if self.mode == "options":
            self.optionsnotebook.SetSize((MySize.x, MySize.y))
            self.optionsnotebook.Layout()

        elif self.mode == "mission":
            self.missionpanel.SetSize((MySize.x, MySize.y))
            self.missionpanel.Layout()

        elif self.mode == "archive":
            self.archivepanel.SetSize((MySize.x, MySize.y))
            self.archivepanel.Layout()

        elif self.mode == "NSGAII":
            self.NSGAIIpanel.SetSize((MySize.x, MySize.y))
            self.NSGAIIpanel.Layout()
            
    def OnNewMission(self, e):
        #If the GUI has not yet loaded anything then create a new mission. Otherwise as for permission first.
        if self.mode == "":
            self.dirname = self.homedir
            self.filename = "default.emtgopt"
            self.missionoptions = MO.MissionOptions(os.path.join(self.dirname, self.filename))
            
            self.mode = "options"
            self.fileMenu.Enable(wx.ID_SAVE, True)
            self.fileMenu.Enable(wx.ID_EDIT, True)
            self.lblWelcome.Show(False)
            self.InitializeMissionOptionsEditor()
        else:
            dlg = wx.MessageDialog(self,
                    "Do you really want to create a new mission? This will clear your current GUI settings.",
                    "Confirm New", wx.OK|wx.CANCEL|wx.ICON_QUESTION)
            result = dlg.ShowModal()
            dlg.Destroy()
            if result == wx.ID_OK:
                #destroy previous options memory block if you have one
                if self.mode == "options":
                    self.mode = ""
                    self.missionoptions = []
                    self.optionsnotebook.Destroy()

                elif self.mode == "mission":
                    self.mode = ""
                    self.mission = []
                    self.missionpanel.Destroy()

                elif self.mode == "archive":
                    self.mode = ""
                    self.archive = []
                    self.archivepanel.Destroy()

                elif self.mode == "NSGAII":
                    self.mode = ""
                    self.NSGAII = []
                    self.NSGAIIpanel.Destroy()

                #attempt to open a new options file
                self.dirname = self.homedir
                self.filename = "default.emtgopt"
                self.missionoptions = MO.MissionOptions()
                
                if self.missionoptions.success == 1:
                    self.mode = "options"
                    self.fileMenu.Enable(wx.ID_SAVE, True)
                    self.fileMenu.Enable(wx.ID_EDIT, True)
                    self.lblWelcome.Show(False)
                    self.InitializeMissionOptionsEditor()
        
    def OnOpen(self, e):
        self.OpenFile(e)
        
    def OnSave(self, e):
        self.SetFocus()
        self.SaveFile(e)

    def OnPEATSA(self, event):
        """Open a local workspace with a separate, selectable campaign directory."""
        import sys
        from pathlib import Path
        from threading import Thread

        with wx.DirDialog(self, "Select an empty or existing PEATSA campaign folder") as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            folder = dialog.GetPath()
        command = [sys.executable, "-m", "PyEMTG.PEATSA", "gui", "--no-browser", "-o", folder]
        executable = Path(self.emtgpath.strip().strip('"')).expanduser()
        if not executable.is_absolute():
            executable = Path(self.homedir) / executable
        if executable.is_file():
            command.extend(["-e", str(executable)])
        if self.mode == "options":
            with wx.SingleChoiceDialog(self, "Choose a starting point", "PEATSA",
                                       ["Saved version of " + self.filename, "Earth–Venus–Mars tutorial"]) as choice:
                if choice.ShowModal() != wx.ID_OK:
                    return
                if choice.GetSelection() == 0:
                    if not executable.is_file():
                        wx.MessageBox("Configure EMTG_path in PyEMTG.options to run a study.", "PEATSA")
                        return
                    mission = (Path(self.dirname) / self.filename).resolve()
                    try:
                        lines = mission.read_text(encoding="utf-8-sig").splitlines()
                    except (OSError, UnicodeError) as exc:
                        wx.MessageBox(f"Save the mission before opening PEATSA.\n{exc}", "PEATSA")
                        return
                    command.extend(["--template", str(mission)])
                    # Use paths from the saved file, never unsaved editor values.
                    saved = dict(parts for line in lines if len(parts := line.split(None, 1)) == 2)
                    for flag, key in [("--hardware", "HardwarePath"), ("--universe", "universe_folder")]:
                        value = saved.get(key, "").strip().strip('"')
                        path = mission.parent / value if value else None
                        if not path or not path.is_dir():
                            with wx.DirDialog(self, "Select " + flag[2:] + " directory") as dialog:
                                if dialog.ShowModal() != wx.ID_OK:
                                    return
                                path = Path(dialog.GetPath())
                        command.extend([flag, str(path)])
        def ready(url):
            try:
                if webbrowser.open(url):
                    return
            except (OSError, webbrowser.Error):
                pass
            wx.MessageBox("Open this local workspace in a browser.\n" + url, "PEATSA")

        def launch():
            # Wait off the wx thread for the actual server, including manifest validation.
            try:
                with subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1],
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, text=True, errors="replace",
                                      env=dict(os.environ, PYTHONIOENCODING="utf-8"), encoding="utf-8",
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
                    diagnostics = ""
                    opened = False
                    for line in child.stdout:
                        if not opened and line.startswith("Open http://127.0.0.1:"):
                            opened = True
                            wx.CallAfter(ready, line.split()[1])
                        else:
                            diagnostics = (diagnostics + line)[-1200:]
                    if child.wait() or not opened:
                        raise RuntimeError(diagnostics.strip() or f"Workspace exited with code {child.returncode}")
            except (OSError, RuntimeError) as exc:
                if wx.GetApp():
                    wx.CallAfter(wx.MessageBox, f"Could not run the PEATSA workspace.\n{exc}", "PEATSA")

        Thread(target=launch, daemon=True).start()

    def OnRun(self, e):
        self.SetFocus()
        saved = self.SaveFile(e)

        if saved:
            if platform.system() == 'Windows':
                os.system('start ' + self.emtgpath.strip() + ' ' + os.path.join(self.dirname, self.filename))
            else:
                pyemtg_dir = os.path.split( os.path.realpath(__file__) )[0]
                emtg_dir = pyemtg_dir.replace('/PyEMTG'.replace('/',os.sep),'')
                emtg_exec = os.path.join(emtg_dir,'emtg')
                full_file_name = os.path.join(self.dirname,self.filename)
                str_cmd = emtg_exec + ' ' + full_file_name
                print(str_cmd)
                proc = subprocess.call(str_cmd,shell=True)
                if proc != 0:
                    print("call failed")
        
    def OnEdit(self, e):
        webbrowser.open(os.path.join(self.dirname, self.filename))
        
    def OnExit(self, e):
        self.SetFocus()
        if self.mode == "options":
            dlg = wx.MessageDialog(self,
            "Save changes?",
            "Confirm Exit", wx.YES|wx.NO|wx.CANCEL|wx.ICON_QUESTION)
            result = dlg.ShowModal()
            dlg.Destroy()
            if result == wx.ID_NO:
                self.Destroy()
            elif result == wx.ID_YES:
                saved = self.SaveFile(e)
                if saved:
                    self.Destroy()
        
        else:
            self.Destroy()
        
    
    def OpenFile(self, e):
        dlg = wx.FileDialog(self, message="Open an EMTG file", defaultDir=self.dirname, defaultFile="",
                            wildcard="*.emtgopt;*.emtg;*.NSGAII", style=wx.FD_OPEN)
        if dlg.ShowModal() == wx.ID_OK:
            self.filename = dlg.GetFilename()
            self.dirname = dlg.GetDirectory()

            fileparts = self.filename.split(".")
        

            #before we actually open the new file, we need to clear memory associated with whatever file we currently have open
            if self.mode == "options":
                self.missionoptions = []
                self.optionsnotebook.Destroy()
                
            elif self.mode == "mission":
                self.mission = []
                self.missionpanel.Destroy()

            elif self.mode == "archive":
                self.archive = []
                self.archivepanel.Destroy()

            elif self.mode == "NSGAII":
                self.NSGAII = []
                self.NSGAIIpanel.Destroy()

            self.mode = ""

            #next open the new file
            if fileparts[1] == "emtgopt":
                

                import sys
                import inspect
                currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
                sys.path.append(currentdir + "/" + 'Converters')
                from Convert_emtgopt_v1_to_v2 import Convert_emtgopt_v1_to_v2

                self.missionoptions = Convert_emtgopt_v1_to_v2(os.path.join(self.dirname, self.filename))

                if self.missionoptions.success == 1:
                    self.mode = "options"
                    self.lblWelcome.Show(False)
                    self.InitializeMissionOptionsEditor()
                    self.fileMenu.Enable(wx.ID_SAVE, True)
                    self.fileMenu.Enable(wx.ID_EDIT, True)

            elif fileparts[1] == "emtg":
                self.mission = Mission.Mission(os.path.join(self.dirname, self.filename))
                if self.mission.success == 1:
                    self.mode = "mission"
                    self.lblWelcome.Show(False)
                    self.missionpanel = MissionPanel.MissionPanel(self, self.mission)
                    self.missionpanel.SetSize(self.GetSize())
                    self.fileMenu.Enable(wx.ID_EDIT, True)

            elif fileparts[1] == "emtg_archive":
                self.archive = Archive.Archive(os.path.join(self.dirname, self.filename))
                if self.archive.success == 1:
                    self.mode = "archive"
                    self.lblWelcome.Show(False)
                    self.InitializeArchiveProcessor()
                    self.fileMenu.Enable(wx.ID_EDIT, True)
                    self.fileMenu.Enable(wx.ID_SAVE, False)

            elif fileparts[1] == "NSGAII":
                self.NSGAII = NSGAIIpopulation.NSGAII_outerloop_population(os.path.join(self.dirname, self.filename))
                if self.NSGAII.success == 1:
                    self.mode = "NSGAII"
                    self.lblWelcome.Show(False)
                    self.InitializeNSGAIIPanel()
                    self.fileMenu.Enable(wx.ID_EDIT, True)
                    self.fileMenu.Enable(wx.ID_SAVE, False)

            else:
                errordlg = wx.MessageDialog(self, "Unrecognized file type.", "EMTG Error", wx.OK)
                errordlg.ShowModal()
                errordlg.Destroy()

        dlg.Destroy()


    
    def SaveFile(self, e):
        extension = []
        if self.mode == "options":
            dialogtitle = self.missionoptions.mission_name
            ext = ".emtgopt"
            extension = "*" + ext

        dlg = wx.FileDialog(self, "Save", self.dirname, dialogtitle + ext, extension, wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT)
        if dlg.ShowModal() == wx.ID_OK:
            saved = True
            self.filename = dlg.GetFilename()
            self.dirname = dlg.GetDirectory()
            
            if self.mode == "options":
                self.missionoptions.write_options_file(os.path.join(self.dirname, self.filename), not self.missionoptions.print_only_non_default_options)
        else:
            saved = False
        
        dlg.Destroy()

        return saved

    def InitializeArchiveProcessor(self):
        #create and size an Archive panel object
        self.archivepanel = ArchivePanel.ArchivePanel(self, self.archive)
        self.archivepanel.SetSize(self.GetSize())

    def InitializeNSGAIIPanel(self):
        self.NSGAIIpanel = NSGAIIpanel.NSGAIIpanel(self, self.NSGAII)
        self.NSGAIIpanel.SetSize(self.GetSize())
        
    def InitializeMissionOptionsEditor(self):
        #create an options notebook object
        self.optionsnotebook = OptionsNotebook.OptionsBook(self, self.missionoptions)
        
        #update the latest information from the missionoptions object into the GUI
        self.optionsnotebook.update()
        self.optionsnotebook.SetSize(self.GetClientSize())
