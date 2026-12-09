# SPDX-License-Identifier: GPL-3.0-or-later
{
  description = "Emu Tracker: download emulator releases from their official pages and archive old versions";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: rec {
        emutracker = pkgs.callPackage ./packaging/nix/package.nix { };
        default = emutracker;
      });

      overlays.default = final: prev: {
        emutracker = final.callPackage ./packaging/nix/package.nix { };
      };

      # `nix develop`: a shell with everything needed to run emutracker_gui.py from source
      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = [
            (pkgs.python3.withPackages (ps: [
              ps.pyside6
              ps.certifi
              ps.py7zr
            ]))
          ];
        };
      });
    };
}
