; Instalador do Bubble para Windows (Inno Setup).  iscc /DVersion=1.0.0 packaging\bubble.iss
#ifndef Version
  #define Version "1.0.0"
#endif

[Setup]
AppId={{6F3C2B1E-5A7D-4B8E-9C21-B0BB1E5A1E01}
AppName=Bubble
AppVersion={#Version}
AppPublisher=Bubble
DefaultDirName={autopf}\Bubble
DefaultGroupName=Bubble
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=Bubble-Setup-Windows
SetupIconFile=..\static\icon.ico
UninstallDisplayIcon={app}\Bubble.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de trabalho"; Flags: unchecked

[Files]
Source: "..\dist\Bubble\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Bubble"; Filename: "{app}\Bubble.exe"
Name: "{autodesktop}\Bubble"; Filename: "{app}\Bubble.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Bubble.exe"; Description: "Abrir o Bubble"; Flags: nowait postinstall skipifsilent

; As notas ficam em %APPDATA%\Bubble e não são apagadas ao desinstalar.
