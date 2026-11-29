#define MyAppName "Video Summarizer"
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppExeName "VideoSummarizer.exe"

[Setup]
AppId={{8E9B7F54-9D31-4C86-B231-A8C4E91E2011}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\VideoSummarizer
DefaultGroupName={#MyAppName}
OutputDir=..\..\release
OutputBaseFilename=VideoSummarizer-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\..\dist\VideoSummarizer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{#MyAppName} (Floating Widget)"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--float"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
