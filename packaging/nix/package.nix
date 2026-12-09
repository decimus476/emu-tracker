# SPDX-License-Identifier: GPL-3.0-or-later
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
  # single source of the version: __version__ in src/emutracker/__init__.py
  version = lib.head (
    lib.match ''.*__version__ = "([^"]+)".*'' (
      lib.replaceStrings [ "\n" ] [ " " ] (builtins.readFile (src + "/src/emutracker/__init__.py"))
    )
  );
  pythonEnv = python3.withPackages (ps: [
    ps.pyside6
    ps.certifi
    ps.py7zr # unpack .7z downloads
  ]);
in
stdenv.mkDerivation {
  pname = "emutracker";
  inherit version;

  src = lib.fileset.toSource {
    root = src;
    fileset = lib.fileset.unions [
      (src + "/emutracker_gui.py")
      (src + "/emutracker.py")
      (src + "/src")
      (src + "/definitions")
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
    makeWrapper ${pythonEnv}/bin/python3 $out/bin/emutracker \
      --add-flags $out/share/emutracker/emutracker_gui.py \
      --prefix PATH : ${lib.makeBinPath [ _7zz ]} \
      "''${qtWrapperArgs[@]}"
  '';

  meta = {
    description = "Download emulator releases from their official pages and archive old versions";
    mainProgram = "emutracker";
    license = lib.licenses.gpl3Plus;
    platforms = lib.platforms.linux;
  };
}
