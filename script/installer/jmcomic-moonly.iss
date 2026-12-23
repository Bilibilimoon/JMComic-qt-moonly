; ============================================================================
; JMComic-qt-moonly - Windows 安装脚本（Inno Setup 6；默认 nosr，--full 为完整超分版）
;
; 推荐编译：.venv\Scripts\python.exe script\build_windows_installer.py（nosr）
;           build\venv-sr\Scripts\python.exe script\build_windows_installer.py --full（完整超分）
; 手工编译（仓库根目录；先设 INNO_SETUP_ISCC 指向 ISCC.exe，或 ISCC 在 PATH 中）：
;   "%INNO_SETUP_ISCC%" script\installer\jmcomic-moonly.iss
;
; 设计要点：
;   * AppId 固定且唯一；升级安装时由 UsePreviousAppDir=yes 自动沿用上次安装目录，
;     并由 UsePreviousTasks=yes 记住桌面快捷方式等任务选择。
;   * PrivilegesRequired=lowest：无需管理员权限；默认目录为 {autopf}\JMComic-qt-moonly
;     （低权限时即 %LOCALAPPDATA%\Programs\JMComic-qt-moonly），也可手动改路径。
;   * 用户数据由应用保存在 %LOCALAPPDATA%\JMComic-qt-moonly（不在安装目录内）；
;     本安装脚本与卸载程序都不删除该数据目录，升级/卸载均保留数据。
;   * 只安装 dist\app\JMComic-qt-moonly\* 下的文件；绝不包含 src\data、token、数据库。
;
; SourceDir 相对本脚本所在目录（script\installer）指向仓库根目录，
; 因此下方源文件路径均以仓库根为基准。
; ============================================================================

#define MyAppName "JMComic-qt-moonly"
#define MyAppExeName "JMComic-qt-moonly.exe"

; 正式版 = 1.3.11。构建脚本仅在升级验证时用 ISCC /D 覆盖为 1.3.11.1 的测试包。
#ifndef MyAppVersion
  #define MyAppVersion "1.3.11"
#endif
#ifndef MyAppOutputDir
  #define MyAppOutputDir "dist\installer"
#endif
#ifndef MyAppOutputBase
  #define MyAppOutputBase "JMComic-qt-moonly-Setup-" + MyAppVersion
#endif

[Setup]
; 固定唯一 AppId（GUID 不带外层花括号；Inno 脚本里用 {{ 转义字面量 {）。
AppId={{740AE30D-E790-4AD0-8C76-9F6D0932DDBF}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppName}
AppComments=Windows build. User data is kept in %LOCALAPPDATA%\JMComic-qt-moonly.
DefaultDirName={autopf}\JMComic-qt-moonly
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
DisableDirPage=no
UsePreviousAppDir=yes
UsePreviousTasks=yes
DisableProgramGroupPage=yes
AllowNoIcons=yes
Uninstallable=yes
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=res\icon\icon.ico
LicenseFile=LICENSE
OutputDir={#MyAppOutputDir}
OutputBaseFilename={#MyAppOutputBase}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SourceDir=..\..

[Files]
; 唯一来源：PyInstaller onedir 输出目录。不要在这里添加 src\data / tests / docs。
Source: "dist\app\JMComic-qt-moonly\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
; 安装完成后可勾选“立即运行”；静默安装不会自动启动。
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

; 注意：故意不写 [UninstallDelete] 删除 %LOCALAPPDATA%\JMComic-qt-moonly；
; 用户数据与下载任务必须跨升级/卸载保留。
