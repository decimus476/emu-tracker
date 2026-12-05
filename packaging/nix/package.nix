{
  lib,
  stdenv,
  python3,
  qt6,
  makeWrapper,
  _7zz,
}:

let
  src = ../..;
  # single source of the version: __version__ in emu_gui.py
  version = lib.head (
    lib.match ''.*__version__ = "([^"]+)".*'' (
      lib.replaceStrings [ "\n" ] [ " " ] (builtins.readFile (src + "/emu_gui.py"))
    )
  );
  pythonEnv = python3.withPackages (ps: [
    ps.pyside6
    ps.certifi
    ps.py7zr # unpack .7z downloads
  ]);
in
stdenv.mkDerivation {
  pname = "emu-tracker";
  inherit version;

  src = lib.fileset.toSource {
    root = src;
    fileset = lib.fileset.unions [
      (src + "/emu_gui.py")
      (src + "/emu_tracker.py")
      (src + "/assets")
      (src + "/packaging/linux")
    ];
  };

  nativeBuildInputs = [
    makeWrapper
    qt6.wrapQtAppsHook
  ];
  buildInputs = [
    qt6.qtbase
    qt6.qtwayland
  ];
  dontWrapQtApps = true; # the launcher is wrapped by hand below
  dontBuild = true;

  installPhase = ''
    runHook preInstall
    NO_LAUNCHER=1 sh packaging/linux/install.sh "$out" ""
    runHook postInstall
  '';

  # Qt plugin paths (Wayland, platform themes / native file dialogs) come from qtWrapperArgs
  preFixup = ''
    makeWrapper ${pythonEnv}/bin/python3 $out/bin/emu-tracker \
      --add-flags $out/share/emu-tracker/emu_gui.py \
      --prefix PATH : ${lib.makeBinPath [ _7zz ]} \
      "''${qtWrapperArgs[@]}"
  '';

  meta = {
    description = "Download emulators from their official release pages and keep them up to date";
    mainProgram = "emu-tracker";
    license = lib.licenses.gpl3Plus;
    platforms = lib.platforms.linux;
  };
}
