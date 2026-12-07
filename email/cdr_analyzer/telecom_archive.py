"""
Compressed files (zip, 7z, rar, tar / tgz) -> data files inside them.

* The archive itself is never changed: its files are extracted to a temporary folder.
* Password-protected archives: needs_password() tells the window to ask the user, extract(..., password) uses it.
* zip  : built-in (ZipCrypto). AES-encrypted zip needs the package "pyzipper".
* 7z   : needs the package "py7zr".
* rar  : needs the package "rarfile" and the UnRAR / WinRAR program.
* tar, tar.gz, tgz, tar.bz2, tar.xz : built-in.
Archives inside archives are opened too (same password is tried for them).
"""
import os
import re
import shutil
import tarfile
import tempfile
import zipfile
import zlib

DATA_EXT = (".csv", ".txt", ".xlsx", ".xls", ".xlsm", ".xlsb", ".gz", ".dat", ".tsv")
TAR_EXT = (".tar", ".tgz", ".tar.gz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")
ARCH_EXT = (".zip", ".7z", ".rar") + TAR_EXT
TEMP_ROOT = os.path.join(tempfile.gettempdir(), "CDR_Analyzer_unzip")


class PasswordNeeded(Exception):
    pass


class WrongPassword(Exception):
    pass


class ArchiveError(Exception):
    pass


def is_archive(path):
    return str(path).lower().endswith(ARCH_EXT)


def _is_data(name):
    low = name.lower()
    return low.endswith(DATA_EXT) and not low.endswith(TAR_EXT) and not os.path.basename(low).startswith("~$")


def _safe_rel(name):
    """member name -> safe relative path (no absolute path, no '..')"""
    parts = [p for p in re.split(r"[\\/]+", name) if p not in ("", ".", "..")]
    parts = [re.sub(r'[<>:"|?*\x00-\x1f]', "_", p) for p in parts]
    return os.path.join(*parts) if parts else "file"


def _zip_module():
    try:
        import pyzipper
        return pyzipper, True
    except Exception:
        return zipfile, False


def needs_password(path):
    low = path.lower()
    try:
        if low.endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                return any(i.flag_bits & 0x1 for i in z.infolist())
        if low.endswith(".7z"):
            import py7zr
            with py7zr.SevenZipFile(path, "r") as z:
                return z.needs_password()
        if low.endswith(".rar"):
            import rarfile
            with rarfile.RarFile(path) as z:
                return z.needs_password()
    except ImportError:
        return False
    except Exception:
        return False
    return False


def new_temp_dir(archive):
    os.makedirs(TEMP_ROOT, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.basename(archive))[:40]
    return tempfile.mkdtemp(prefix=stem + "_", dir=TEMP_ROOT)


def cleanup_temp():
    shutil.rmtree(TEMP_ROOT, ignore_errors=True)


def extract(path, dest, password=None, depth=0):
    """Extracts the data files of the archive into dest.
    Returns list of (extracted_path, name_inside_archive). Raises PasswordNeeded / WrongPassword / ArchiveError."""
    low = path.lower()
    pwd = password.encode("utf-8") if isinstance(password, str) and password else None
    out = []
    try:
        if low.endswith(".zip"):
            out = _zip(path, dest, pwd)
        elif low.endswith(".7z"):
            out = _7z(path, dest, password)
        elif low.endswith(".rar"):
            out = _rar(path, dest, password)
        elif low.endswith(TAR_EXT):
            out = _tar(path, dest)
        else:
            raise ArchiveError("Not a supported archive")
    except (PasswordNeeded, WrongPassword, ArchiveError):
        raise
    except Exception as e:
        raise ArchiveError(str(e)[:200])
    # archives inside the archive
    final = []
    for p, inner in out:
        if is_archive(p) and depth < 3:
            sub = p + "_files"
            os.makedirs(sub, exist_ok=True)
            try:
                for q, n2 in extract(p, sub, password, depth + 1):
                    final.append((q, inner + " > " + n2))
            except (PasswordNeeded, WrongPassword, ArchiveError):
                pass
        elif _is_data(p):
            final.append((p, inner))
    return final


def _write(dest, name, data_iter):
    target = os.path.join(dest, _safe_rel(name))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "wb") as f:
        for chunk in data_iter:
            f.write(chunk)
    return target


def _zip(path, dest, pwd):
    mod, aes = _zip_module()
    out = []
    try:
        z = mod.AESZipFile(path) if aes else mod.ZipFile(path)
    except zipfile.BadZipFile as e:
        raise ArchiveError(f"Damaged zip file: {e}")
    with z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if any(i.flag_bits & 0x1 for i in infos) and not pwd:
            raise PasswordNeeded()
        for i in infos:
            if not (_is_data(i.filename) or is_archive(i.filename)):
                continue
            try:
                with z.open(i, pwd=pwd if i.flag_bits & 0x1 else None) as src:
                    t = _write(dest, i.filename, iter(lambda: src.read(1 << 20), b""))
            except RuntimeError as e:
                if "password" in str(e).lower():
                    raise WrongPassword()
                raise ArchiveError(str(e))
            except (zlib.error, zipfile.BadZipFile) as e:
                if pwd:
                    raise WrongPassword()
                raise ArchiveError(str(e))
            except NotImplementedError:
                raise ArchiveError("This zip uses AES encryption. Install the package 'pyzipper' "
                                   "(pip install pyzipper) and add the file again.")
            out.append((t, i.filename))
    return out


def _7z(path, dest, password):
    try:
        import py7zr
    except ImportError:
        raise ArchiveError("7z files need the package 'py7zr' (pip install py7zr).")
    with py7zr.SevenZipFile(path, "r") as z:
        if z.needs_password() and not password:
            raise PasswordNeeded()
    try:
        with py7zr.SevenZipFile(path, "r", password=password or None) as z:
            names = [n for n in z.getnames() if _is_data(n) or is_archive(n)]
            tmp = tempfile.mkdtemp(dir=dest)
            z.extract(path=tmp, targets=names)
    except Exception as e:
        if password:
            raise WrongPassword()
        raise ArchiveError(str(e)[:200])
    out = []
    for n in names:
        src = os.path.join(tmp, n)
        if os.path.isfile(src):
            t = os.path.join(dest, _safe_rel(n))
            os.makedirs(os.path.dirname(t), exist_ok=True)
            shutil.move(src, t)
            out.append((t, n))
    shutil.rmtree(tmp, ignore_errors=True)
    return out


def _rar(path, dest, password):
    try:
        import rarfile
    except ImportError:
        raise ArchiveError("rar files need the package 'rarfile' (pip install rarfile) and WinRAR / UnRAR.")
    out = []
    with rarfile.RarFile(path) as z:
        if z.needs_password() and not password:
            raise PasswordNeeded()
        if password:
            z.setpassword(password)
        for i in z.infolist():
            if i.is_dir() or not (_is_data(i.filename) or is_archive(i.filename)):
                continue
            try:
                with z.open(i) as src:
                    t = _write(dest, i.filename, iter(lambda: src.read(1 << 20), b""))
            except rarfile.BadRarFile:
                raise WrongPassword() if password else ArchiveError("Damaged rar file")
            except rarfile.RarCannotExec:
                raise ArchiveError("WinRAR / UnRAR program not found - install WinRAR to open rar files.")
            except Exception as e:
                if password and "password" in str(e).lower():
                    raise WrongPassword()
                raise ArchiveError(str(e)[:200])
            out.append((t, i.filename))
    return out


def _tar(path, dest):
    out = []
    with tarfile.open(path, "r:*") as z:
        for m in z.getmembers():
            if not m.isfile() or not (_is_data(m.name) or is_archive(m.name)):
                continue
            src = z.extractfile(m)
            if src is None:
                continue
            t = _write(dest, m.name, iter(lambda: src.read(1 << 20), b""))
            out.append((t, m.name))
    return out
