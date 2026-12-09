# SPDX-License-Identifier: GPL-3.0-or-later
# Native .rpm: pure Python, uses the distro's own PySide6 (Fedora, openSUSE...).
# Build with packaging/rpm/build.sh (makes the source tarball, passes the version in).
%global app_version %{?app_version}%{!?app_version:0}
# There is no changelog section, so take the build date from SOURCE_DATE_EPOCH / now
%global source_date_epoch_from_changelog 0

Name:           emutracker
Version:        %{app_version}
Release:        1%{?dist}
Summary:        Download emulator releases from their official pages and archive old versions
License:        GPL-3.0-or-later AND OFL-1.1
URL:            https://github.com/decimus476/emutracker
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  desktop-file-utils
Requires:       python3 >= 3.10
# Fedora: python3-pyside6, openSUSE: python3xx-pyside6 - both provide this
Requires:       python3dist(pyside6)
Requires:       ca-certificates
Recommends:     7zip
Suggests:       python3dist(py7zr)
# called emu-tracker before 1.7.0
Obsoletes:      emu-tracker < 1.7.0
Provides:       emu-tracker = %{version}-%{release}

%description
Emu Tracker downloads emulators and emulator front ends from their official
release pages as they come out, and keeps an archive of older versions. It
collects the download files; it doesn't install or update them. Retro,
console-styled desktop app with a command-line mode (emutracker cli).
Emulators and launchers are third-party software under their own licences;
this tool is not affiliated with any of them.

%prep
%autosetup

%build
# nothing to build: pure Python

%install
sh packaging/linux/install.sh %{buildroot} %{_prefix}

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/emutracker.desktop

%files
%license LICENSE
%doc README.md
%{_bindir}/emutracker
%{_datadir}/emutracker/
%{_datadir}/applications/emutracker.desktop
%{_datadir}/icons/hicolor/*/apps/emutracker.png
