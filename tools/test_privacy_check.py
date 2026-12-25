#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "privacy_check.py"
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))


def _run(args, *, cwd=None, env=None, input_bytes=None):
    e = os.environ.copy()
    if env:
        e.update(env)
    # ensure we can remove env vars by passing value None
    if env:
        for k, v in env.items():
            if v is None and k in e:
                del e[k]
    cp = subprocess.run(
        [sys.executable, str(SCRIPT)] + list(args),
        cwd=str(cwd) if cwd else None,
        env=e,
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return cp


def _run_json(args, *, cwd=None, env=None):
    with tempfile.TemporaryDirectory() as td:
        jout = Path(td) / "out.json"
        cp = _run(list(args) + ["--json-out", str(jout)], cwd=cwd, env=env)
        obj = None
        if jout.exists():
            obj = json.loads(jout.read_text(encoding="utf-8"))
        return cp, obj


def _git(args, cwd, check=True):
    cp = subprocess.run(["git"] + list(args), cwd=str(cwd), stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, check=check)
    return cp


def _git_out(args, cwd):
    return _git(args, cwd, check=True).stdout


def _init_repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    repo.mkdir()
    _git(["init"], repo)
    _git(["config", "user.email", "test@example.invalid"], repo)
    _git(["config", "user.name", "Test User"], repo)
    # ensure default branch name stable
    _git(["checkout", "-b", "main"], repo)
    return repo


def _commit(repo: Path, name: str, content: bytes, *, mode="100644"):
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    _git(["add", name], repo)
    _git(["commit", "-m", f"add {name}"], repo)
    return _git_out(["rev-parse", "HEAD"], repo).decode().strip()


def _commit_msg(repo: Path, name: str, content: bytes, msg: str):
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    _git(["add", name], repo)
    _git(["commit", "-m", msg], repo)
    return _git_out(["rev-parse", "HEAD"], repo).decode().strip()


def _head(repo: Path) -> str:
    return _git_out(["rev-parse", "HEAD"], repo).decode().strip()


def _make_denylist(tmp: Path, terms):
    p = tmp / "deny.txt"
    p.write_text("\n".join(terms) + "\n", encoding="utf-8")
    return p


# Build fixture-sensitive strings by concatenation to avoid self-matching.
def _linux_home(user="exam" + "pleuser"):
    return ("/" + "home" + "/" + user + "/").encode()


def _linux_home_bare(user="exam" + "pleuser"):
    return ("/" + "home" + "/" + user).encode()


def _mac_users(user="exam" + "pleuser"):
    return ("/" + "Us" + "ers" + "/" + user + "/").encode()


def _win_backslash(user="exam" + "pleuser"):
    return ("C:" + "\\" + "Us" + "ers" + "\\" + user + "\\").encode()


def _win_json_escaped(user="exam" + "pleuser"):
    # Two backslash chars in the bytes (as in JSON-escaped path)
    bs = "\\"
    return ("C:" + bs + bs + "Us" + "ers" + bs + bs + user + bs + bs).encode()


def _win_slash(user="exam" + "pleuser"):
    return ("C:" + "/" + "Us" + "ers" + "/" + user + "/").encode()


class PrivacyCheckTests(unittest.TestCase):

    def test_01_general_pass_clean_repo(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "hello.txt", b"hello world\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
            self.assertIn(b"GENERAL_PASS", cp.stdout)

    def test_02_general_detects_linux_path(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"see " + _linux_home() + b"proj\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1)
            self.assertIn(b"FAIL", cp.stdout)

    def test_03_windows_backslash_path(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"path " + _win_backslash() + b"proj\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1)

    def test_04_windows_json_escaped_path(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"path " + _win_json_escaped() + b"proj\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1)

    def test_05_windows_slash_path(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"path " + _win_slash() + b"proj\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1)

    def test_06_uppercase_home_and_users(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            # /HOME/
            p1 = ("/" + "HO" + "ME" + "/" + "exam" + "pleuser" + "/").encode()
            _commit(repo, "f.txt", b"x " + p1 + b"y\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            # C:\USERS\
            p2 = ("C:" + "\\" + "US" + "ERS" + "\\" + "exam" + "pleuser" + "\\").encode()
            _commit(repo, "f.txt", b"x " + p2 + b"y\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1)

    def test_07_unicode_username_segment(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            # unicode username: "üser" built safely
            user = "u" + "\u0308" + "ser"  # decomposed form; also has multibyte bytes
            # but easier use actual unicode char
            user2 = "\u00fc" + "ser"
            p = ("/" + "home" + "/" + user2 + "/").encode("utf-8")
            _commit(repo, "f.txt", b"x " + p + b"y\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1)

    def test_08_space_in_username(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            user = "John" + " " + "Doe"
            p = ("/" + "home" + "/" + user + "/").encode()
            _commit(repo, "f.txt", b"x " + p + b"y\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1)

    def test_09_strict_without_env_exits_3(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            head = _head(repo)
            base = head
            # need a real range; make two commits
            _commit(repo, "g.txt", b"clean2\n")
            head2 = _head(repo)
            env = os.environ.copy()
            env.pop("OSS_PRIVACY_DENYLIST", None)
            # use subprocess directly to control env
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head2, "--base", head],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 3)

    def test_10_strict_empty_denylist_file(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = tmp / "deny.txt"
            deny.write_text("", encoding="utf-8")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 3)

    def test_11_blank_only_denylist(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = tmp / "deny.txt"
            deny.write_text("\n\n  \n", encoding="utf-8")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 3)

    def test_12_nonexistent_denylist(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(tmp / "nope.txt")
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 3)

    def test_13_denylist_inside_repo(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = repo / "deny.txt"
            deny.write_text("secretterm\n", encoding="utf-8")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 3)

    def test_14_invalid_utf8_denylist(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = tmp / "deny.txt"
            deny.write_bytes(b"ok\n\xff\xfe\n")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 3)

    def test_15_dummy_strict_clean(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, ["FICT" + "IONAL_SECRET_123"])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
            self.assertIn(b"DUMMY_STRICT_PASS", cp.stdout)
            self.assertNotIn(b"STRICT_PASS\n", cp.stdout.replace(b"DUMMY_STRICT_PASS", b""))

    def test_16_dummy_strict_detects_term_in_blob(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", ("contains " + secret).encode())
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)
            self.assertIn(b"FAIL", cp.stdout)

    def test_17_term_in_past_commit_blob_deleted_later(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "leak.txt", ("oops " + secret).encode())
            # delete it in next commit
            _git(["rm", "leak.txt"], repo)
            _git(["commit", "-m", "remove leak"], repo)
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_18_term_in_commit_message(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit_msg(repo, "g.txt", b"clean2\n", "msg contains " + secret)
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_19_term_in_author_name_email(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            # commit with author containing secret
            p = repo / "g.txt"
            p.write_bytes(b"clean2\n")
            _git(["add", "g.txt"], repo)
            env_git = os.environ.copy()
            env_git["GIT_AUTHOR_NAME"] = "Name " + secret
            env_git["GIT_AUTHOR_EMAIL"] = "x@example.invalid"
            env_git["GIT_COMMITTER_NAME"] = "Test User"
            env_git["GIT_COMMITTER_EMAIL"] = "test@example.invalid"
            subprocess.run(["git", "commit", "-m", "clean msg"], cwd=str(repo), env=env_git,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_20_term_in_file_name(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, secret + ".txt", b"clean\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_21_uncommitted_worktree_change_not_scanned_strict(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            # dirty uncommitted change containing secret
            (repo / "g.txt").write_text("dirty " + secret, encoding="utf-8")
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
            self.assertIn(b"DUMMY_STRICT_PASS", cp.stdout)

    def test_22_symlink_blob_scanned_as_link_text(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            # outside file containing secret
            outside = tmp / "outside_target.txt"
            outside.write_text("this has " + secret, encoding="utf-8")
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            # symlink whose link text is clean (points to outside by relative path but name is clean)
            link = repo / "link.txt"
            # create symlink with clean name in link text? the link target path is the blob content.
            # Make it point to outside file; the path will contain tmp dir which is fine as long as no secret.
            # Use a clean relative-ish target: ../outside_target.txt
            os.symlink(os.path.relpath(str(outside), str(repo)), str(link))
            _git(["add", "link.txt"], repo)
            _git(["commit", "-m", "add symlink"], repo)
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            # link text is "../outside_target.txt" which does not contain secret -> PASS
            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)

        # Case B: symlink blob containing term as link text -> FAIL
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            # create a symlink whose target path string contains the secret
            # target doesn't need to exist
            link = repo / "link2.txt"
            os.symlink(secret + "_target", str(link))
            _git(["add", "link2.txt"], repo)
            _git(["commit", "-m", "add symlink2"], repo)
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_23_case_insensitive_term_match(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "Fict" + "ional_Sec" + "ret_ABC"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", ("has " + secret.lower()).encode())
            head = _head(repo)
            deny = _make_denylist(tmp, [secret.upper()])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_24_url_encoded_term_match(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "sec ret" + "/val"  # has space and slash
            import urllib.parse
            encoded = urllib.parse.quote(secret, safe="")
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", ("has " + encoded).encode())
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_25_json_escaped_term_match(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "sec" + "ret\tval"  # contains tab -> json escapes it
            j = json.dumps(secret, ensure_ascii=True)
            inner = j[1:-1]
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", ("has " + inner).encode())
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_26_nfc_normalization(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            # precomposed
            pre = "caf" + "\u00e9"
            # decomposed
            decomp = "caf" + "e" + "\u0301"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", ("has " + decomp).encode("utf-8"))
            head = _head(repo)
            deny = _make_denylist(tmp, [pre])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_27_output_contains_no_secrets(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "TOP" + "SECRET_FIXTURE_XYZ"
            user = "exam" + "pleuser"
            fixture_path = ("/" + "home" + "/" + user + "/secretproj/").encode()
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"has " + fixture_path + b" and " + secret.encode())
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            with tempfile.TemporaryDirectory() as td2:
                jout = Path(td2) / "r.json"
                cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                     "--head", head, "--base", base, "--dummy-denylist",
                                     "--metadata-not-applicable", "--json-out", str(jout)],
                                    cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                combined = cp.stdout + cp.stderr
                # also check json content
                jbytes = jout.read_bytes() if jout.exists() else b""
                all_out = combined + jbytes
                self.assertNotIn(secret.encode(), all_out)
                self.assertNotIn(user.encode(), all_out)
                self.assertNotIn(b"secretproj", all_out)
                # denylist path should not appear
                self.assertNotIn(str(deny).encode(), all_out)
                # denylist content should not appear
                self.assertNotIn(b"deny.txt", all_out)  # filename of denylist
                # should still report failure
                self.assertEqual(cp.returncode, 1)

    def test_28_strict_without_metadata_incomplete(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, ["FICT" + "IONAL"])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 2)
            self.assertIn(b"INCOMPLETE", cp.stdout)

    def test_29_metadata_file_containing_term(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            meta = tmp / "meta.txt"
            meta.write_text("report mentions " + secret, encoding="utf-8")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-file", str(meta)],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_30_missing_metadata_file_incomplete(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-file", str(tmp / "nope.txt")],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 2)

    def test_31_release_artifact_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            art = tmp / "artifact.bin"
            art.write_bytes(b"clean artifact")
            manifest = tmp / "manifest.json"
            manifest.write_text(json.dumps({"artifacts": [{"path": str(art), "sha256": "0" * 64}]}), encoding="utf-8")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "release",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable",
                                 "--artifacts-manifest", str(manifest)],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_32_release_artifact_containing_term(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            art = tmp / "artifact.bin"
            art.write_bytes(("leak " + secret).encode())
            import hashlib
            sha = hashlib.sha256(art.read_bytes()).hexdigest()
            manifest = tmp / "manifest.json"
            manifest.write_text(json.dumps({"artifacts": [{"path": str(art), "sha256": sha}]}), encoding="utf-8")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "release",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable",
                                 "--artifacts-manifest", str(manifest)],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1)

    def test_33_release_clean_dummy(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            art = tmp / "artifact.bin"
            art.write_bytes(b"clean artifact")
            import hashlib
            sha = hashlib.sha256(art.read_bytes()).hexdigest()
            manifest = tmp / "manifest.json"
            manifest.write_text(json.dumps({"artifacts": [{"path": str(art), "sha256": sha}]}), encoding="utf-8")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "release",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable",
                                 "--artifacts-manifest", str(manifest)],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
            self.assertIn(b"DUMMY_RELEASE_PRIVACY_PASS", cp.stdout)

    def test_34_malformed_artifacts_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            manifest = tmp / "manifest.json"
            manifest.write_text("{not json", encoding="utf-8")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "release",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable",
                                 "--artifacts-manifest", str(manifest)],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 4)

    def test_35_shallow_clone(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            src_parent = tmp / "src"
            src_parent.mkdir()
            src = _init_repo(src_parent)
            _commit(src, "f.txt", b"clean\n")
            base = _head(src)
            _commit(src, "g.txt", b"clean2\n")
            head = _head(src)
            # shallow clone
            clone = tmp / "clone"
            subprocess.run(["git", "clone", "--depth", "1", "file://" + str(src), str(clone)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            deny = _make_denylist(tmp, ["FICT" + "IONAL"])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            clone_head = _git_out(["rev-parse", "HEAD"], clone).decode().strip()
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", clone_head, "--base", clone_head, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(clone), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            # shallow detected => INCOMPLETE
            self.assertEqual(cp.returncode, 2)

    def test_36_oversize_blob(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "big.bin", b"A" * 2048)
            head = _head(repo)
            deny = _make_denylist(tmp, ["FICT" + "IONAL"])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable", "--max-bytes", "100"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 2)

    def test_37_bad_head_sha(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, ["FICT" + "IONAL"])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", "notasha", "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 3)

    def test_38_general_with_invalid_denylist_env(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(tmp / "missing.txt")
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "general"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 3)

    def test_39_non_utf8_filename_no_crash(self):
        # Simulate by testing scan function directly (easier than creating a real non-utf8 filename commit portably)
        from privacy_check import _scan_bytes, _build_path_patterns
        patterns = _build_path_patterns()
        # name bytes with 0xff
        name = b"bad\xffname.txt"
        hits = _scan_bytes(name, patterns=patterns, terms=["FICT" + "IONAL"])
        self.assertIsInstance(hits, dict)

    def test_40_verdict_separation_dummy_vs_strict(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, ["FICT" + "IONAL"])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            # dummy run
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 0)
            self.assertIn(b"DUMMY_STRICT_PASS", cp.stdout)
            self.assertNotIn(b" privacy[strict]: STRICT_PASS", b"\n" + cp.stdout)
            # Non-dummy strict (real denylist) would be STRICT_PASS but we must not label as dummy
            cp2 = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                  "--head", head, "--base", base,
                                  "--metadata-not-applicable"],
                                 cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp2.returncode, 0)
            self.assertIn(b"STRICT_PASS", cp2.stdout)
            self.assertNotIn(b"DUMMY", cp2.stdout)


    # R19-01
    def test_41_bare_home_path_terminators(self):
        # bare /home/<seg> at EOF
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"see " + _linux_home_bare())
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        # bare + newline
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"see " + _linux_home_bare() + b"\n")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        # bare + space
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"see " + _linux_home_bare() + b" more")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        # bare + punctuation
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"see " + _linux_home_bare() + b").")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        # space-containing username bare + space
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            user = "j" + " " + "doe"
            p = ("/" + "home" + "/" + user).encode()
            _commit(repo, "f.txt", b"see " + p + b" more")
            cp = _run(["--mode", "general"], cwd=repo)
            self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)

    # R19-02
    def test_42_end_of_token_path_variants(self):
        cases = []
        # macOS bare/EOF
        cases.append(b"prefix " + ("/" + "Us" + "ers" + "/" + "exam" + "pleuser").encode())
        # macOS quote-terminated
        cases.append(b'"' + ("/" + "Us" + "ers" + "/" + "exam" + "pleuser").encode() + b'"')
        # windows backslash bare/EOF
        cases.append(b"prefix " + ("C:" + "\\" + "Us" + "ers" + "\\" + "exam" + "pleuser").encode())
        # windows backslash quote-terminated
        cases.append(b'"' + ("C:" + "\\" + "Us" + "ers" + "\\" + "exam" + "pleuser").encode() + b'"')
        # windows json-escaped bare/EOF
        cases.append(b"prefix " + ("C:" + "\\\\" + "Us" + "ers" + "\\\\" + "exam" + "pleuser").encode())
        # windows json-escaped quote-terminated
        cases.append(b'"' + ("C:" + "\\\\" + "Us" + "ers" + "\\\\" + "exam" + "pleuser").encode() + b'"')
        # UNC bare/EOF
        cases.append(b"prefix " + ("\\\\" + "ser" + "ver" + "\\" + "sha" + "re").encode())
        # UNC quote-terminated
        cases.append(b'"' + ("\\\\" + "ser" + "ver" + "\\" + "sha" + "re").encode() + b'"')
        # mixed separators + end-of-token
        cases.append(b"prefix " + ("C:" + "\\\\" + "Us" + "ers" + "/" + "exam" + "pleuser").encode())
        cases.append(b"prefix " + ("C:" + "/" + "Us" + "ers" + "\\\\" + "exam" + "pleuser").encode())
        for i, payload in enumerate(cases):
            with self.subTest(i=i):
                with tempfile.TemporaryDirectory() as td:
                    tmp = Path(td)
                    repo = _init_repo(tmp)
                    _commit(repo, "f.txt", payload)
                    cp = _run(["--mode", "general"], cwd=repo)
                    self.assertEqual(cp.returncode, 1, msg=f"case {i} not detected: {payload!r} {cp.stdout!r} {cp.stderr!r}")

    # R19-03
    def test_43_argparse_does_not_echo_sentinel(self):
        sentinel = "SENTINEL_" + "DO_NOT_LEAK_9f3a"
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            # sentinel as --mode value
            cp = _run(["--mode", sentinel], cwd=repo)
            self.assertEqual(cp.returncode, 3, cp.stdout + cp.stderr)
            combined = cp.stdout + cp.stderr
            self.assertNotIn(sentinel.encode(), combined)
            # sentinel as unknown arg
            cp2 = _run(["--unknown=" + sentinel], cwd=repo)
            self.assertEqual(cp2.returncode, 3, cp2.stdout + cp2.stderr)
            combined2 = cp2.stdout + cp2.stderr
            self.assertNotIn(sentinel.encode(), combined2)

    # R19-05
    def test_44_historical_unicode_space_name_with_term(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            # filename contains unicode + space + secret term (historical-only)
            name = "r\u00e9port " + secret + ".txt"
            _commit(repo, name, b"clean\n")
            _git(["rm", "--", name], repo)
            _git(["commit", "-m", "remove"], repo)
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)

    def test_44b_historical_newline_name_with_term(self):
        # Newline in filename: try; if not portable, fail with explicit report.
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            name = "bad\n" + secret + ".txt"
            try:
                p = repo / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"clean\n")
                _git(["add", "--", name], repo)
                _git(["commit", "-m", "add nl name"], repo)
            except Exception as e:
                self.fail(f"newline-in-filename not portable in this environment: {e}")
            _git(["rm", "--", name], repo)
            _git(["commit", "-m", "remove"], repo)
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-not-applicable"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)

    # R19-06
    def test_45_gitlink_submodule_skipped_in_general(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            # Add a fake gitlink (mode 160000). The OID does not need to exist as a blob.
            fake_oid = "1" * 40
            _git(["update-index", "--add", "--cacheinfo", f"160000,{fake_oid},submod"], repo)
            _git(["commit", "-m", "add gitlink"], repo)
            cp = _run(["--mode", "general"], cwd=repo)
            # Must not be EXECUTION_ERROR; should PASS (no personal path in tracked blobs).
            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
            self.assertIn(b"GENERAL_PASS", cp.stdout)

    # R19-07
    def test_46_json_out_write_failure_single_error_line(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            _commit(repo, "f.txt", b"clean\n")
            bad_out = str(tmp / "no_such_dir" / "out.json")
            cp = _run(["--mode", "general", "--json-out", bad_out], cwd=repo)
            self.assertEqual(cp.returncode, 5, cp.stdout + cp.stderr)
            lines = [l for l in cp.stdout.splitlines() if l.strip()]
            self.assertEqual(len(lines), 1, cp.stdout + cp.stderr)
            self.assertIn(b"EXECUTION_ERROR", lines[0])
            self.assertNotIn(b"PASS", lines[0])

    # R20 Fix 1 (CR-R19-01): undefined obj_entries fallback must be an explicit EXEC error.
    def test_47_git_enumeration_failure_is_exec_error(self):
        import io
        import contextlib
        from unittest import mock
        import privacy_check as pc

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])

            real_run_git = pc._run_git

            def fake_run_git(args, cwd, input_bytes=None):
                if "--filter=object:type=blob" in list(args):
                    return subprocess.CompletedProcess(args=["git"] + list(args), returncode=1,
                                                       stdout=b"", stderr=b"simulated")
                return real_run_git(args, cwd, input_bytes=input_bytes)

            argv = ["--mode", "strict", "--head", head, "--base", base,
                    "--dummy-denylist", "--metadata-not-applicable"]
            env = os.environ.copy()
            env["OSS_PRIVACY_DENYLIST"] = str(deny)
            buf_out, buf_err = io.StringIO(), io.StringIO()
            with mock.patch.object(pc, "_run_git", side_effect=fake_run_git):
                with mock.patch.dict(os.environ, env, clear=False):
                    with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
                        rc = pc.main(argv)
            out = buf_out.getvalue()
            err = buf_err.getvalue()
            combined = out + err
            self.assertEqual(rc, 5, combined)
            self.assertIn("EXECUTION_ERROR", out)
            self.assertNotIn("STRICT_PASS", combined)
            self.assertNotIn(secret, combined)

    # R20 Fix 2 (CR-R19-03): empty/whitespace-only metadata file -> INCOMPLETE.
    def test_48_empty_metadata_file_incomplete(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            meta = tmp / "meta.txt"
            meta.write_bytes(b"")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-file", str(meta)],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 2, cp.stdout + cp.stderr)
            self.assertIn(b"INCOMPLETE", cp.stdout)
            self.assertNotIn(b"STRICT_PASS", cp.stdout + cp.stderr)

    def test_49_whitespace_only_metadata_file_incomplete(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL_SECRET_123"
            _commit(repo, "f.txt", b"clean\n")
            base = _head(repo)
            _commit(repo, "g.txt", b"clean2\n")
            head = _head(repo)
            deny = _make_denylist(tmp, [secret])
            meta = tmp / "meta.txt"
            meta.write_bytes(b" \n\t\r\n  ")
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "strict",
                                 "--head", head, "--base", base, "--dummy-denylist",
                                 "--metadata-file", str(meta)],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 2, cp.stdout + cp.stderr)
            self.assertIn(b"INCOMPLETE", cp.stdout)
            self.assertNotIn(b"STRICT_PASS", cp.stdout + cp.stderr)

    def test_50_denylist_phrase_wrapped_across_lines(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            repo = _init_repo(tmp)
            secret = "FICT" + "IONAL WRAPPED TERM"
            _commit(repo, "f.txt", b"FICTIONAL\nWRAPPED TERM\n")
            deny = _make_denylist(tmp, [secret])
            env = os.environ.copy(); env["OSS_PRIVACY_DENYLIST"] = str(deny)
            cp = subprocess.run([sys.executable, str(SCRIPT), "--mode", "general"],
                                cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
            self.assertIn(b"FAIL", cp.stdout)
            self.assertNotIn(secret.encode(), cp.stdout + cp.stderr)


if __name__ == "__main__":
    unittest.main()

