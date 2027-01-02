"""One local worker. No shell, arbitrary flags, publication or model downloads."""

import fcntl
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

import extracts
import samples
import selection
import store as s

MODELS = {
    "research-llm": ("Qwen 4 · 35B", 8080),
    "clef2-llm": ("Clef-2", 8091),
    "clef2-backbone": ("Clef backbone", 8090),
    "nemotron-decision": ("Nemotron Decision", 8095),
    "glimmer-llm": ("Glimmer", 8083),
    "inkling-llm": ("Inkling", 8081),
    "medgemma-llm": ("MedGemma", 8082),
}
CONTROL = {"research-llm", "clef2-llm", "nemotron-decision"}
TRIAL = "research-confirmation"


def states():
    keys = [
        *MODELS,
        TRIAL,
        "research-passage-study",
        "research-dashboard",
        "research-autopilot",
        "research-autopilot.timer",
        "research-desk-sample.timer",
    ]
    out = subprocess.run(
        [
            "systemctl",
            "--user",
            "show",
            "-p",
            "Id,ActiveState,SubState,MemoryCurrent",
            "--",
            *keys,
        ],
        capture_output=True,
        check=False,
        text=True,
        timeout=5,
    )
    result = {}
    for raw in out.stdout.split("\n\n"):
        r = dict(x.split("=", 1) for x in raw.splitlines() if "=" in x)
        if r.get("Id"):
            result[r["Id"].removesuffix(".service")] = r
    return result


def busy(units, k):
    return units.get(k, {}).get("ActiveState") in (
        "active",
        "activating",
        "deactivating",
        "reloading",
    )


def health(port):
    conn = HTTPConnection("127.0.0.1", port, timeout=0.6)
    try:
        conn.request("GET", "/health")
        return conn.getresponse().status == 200
    except (OSError, ValueError, ConnectionError):
        return False
    finally:
        conn.close()


def services():
    units = states()
    data = []
    for k, r in units.items():
        label, p = MODELS.get(k, (k, None))
        data.append(
            {
                "key": k,
                "label": label,
                "port": p,
                "control": k in CONTROL,
                "state": r["ActiveState"],
                "sub": r["SubState"],
                "memory": int(r["MemoryCurrent"])
                if r.get("MemoryCurrent", "").isdigit()
                else None,
                "ready": health(p) if p and busy(units, k) else None,
            }
        )
    return data


def model(action, key, *, cancel_job_id=None):
    if key not in CONTROL or action not in ("start", "stop"):
        raise ValueError("Unknown service")
    u = states()
    if busy(u, TRIAL) or busy(u, "research-autopilot"):
        raise ValueError("A research batch owns the models")
    if action == "start":
        allowed = (
            {key}
            if key == "nemotron-decision"
            else {"research-llm", "clef2-llm", "clef2-backbone"}
        )
        if any(busy(u, k) for k in MODELS.keys() - allowed):
            raise ValueError("Stop conflicting model first")
    if cancel_job_id is None:
        subprocess.run(
            ["systemctl", "--user", action, key + ".service"], timeout=320, check=True
        )
        return
    proc = subprocess.Popen(["systemctl", "--user", action, key + ".service"])
    deadline = time.monotonic() + 320
    try:
        while proc.poll() is None:
            with s.db() as c:
                row = c.execute(
                    "SELECT state FROM jobs WHERE id=?", (cancel_job_id,)
                ).fetchone()
                if row and row[0] == "stopping":
                    raise InterruptedError
            if time.monotonic() > deadline:
                raise TimeoutError
            time.sleep(0.5)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, proc.args)


def url_ok(url):
    u = urlsplit(url)
    if not (
        url.startswith("https://")
        and u.hostname
        and u.port in (None, 443)
        and u.username is None
        and not u.fragment
        and re.fullmatch("[a-zA-Z0-9.-]+(:443)?", u.netloc)
        and "." in u.hostname
        and not re.search(r"[\s\\\x00-\x1f]", url)
    ):
        raise ValueError(
            "Use a public HTTPS article URL without a login, fragment or custom port"
        )
    try:
        ips = [
            ipaddress.ip_address(z[4][0])
            for z in socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
        ]
    except OSError:
        raise ValueError("Could not resolve article host")
    if not ips or any(not p.is_global or p.is_multicast for p in ips):
        raise ValueError("Private addresses are blocked")
    return url


def submit(options, label):
    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        if (
            c.execute(
                "SELECT count(*) FROM jobs WHERE state IN ('queued','running','stopping')"
            ).fetchone()[0]
            >= 50
        ):
            raise ValueError("Queue full")
        raw = json.dumps(options, sort_keys=True)
        if c.execute(
            "SELECT id FROM jobs WHERE options=? AND state IN ('queued','running','stopping')",
            (raw,),
        ).fetchone():
            raise ValueError("This request is already queued")
        return c.execute(
            "INSERT INTO jobs(label,options,state,created) VALUES(?,?,'queued',?)",
            (label, raw, time.time()),
        ).lastrowid


def can_retry(row):
    import contributions

    folder = s.STATE / "trial" / f"case{row['case']:03d}"
    return bool(
        row.get("coverage")
        and row["outcome"] in contributions.RETRY
        and (folder / "trial/selection.json").is_file()
        and (folder / "trial/packet.json").is_file()
    )


def execute(job):
    opts = json.loads(job["options"])
    jid = job["id"]
    root = s.STATE / "jobs" / str(jid)
    root.mkdir(parents=True)
    op = opts["op"]
    env = os.environ.copy()
    for k in (
        "RESEARCH_REPLAY_PLAN",
        "RESEARCH_REVIEW_DIR",
        "RESEARCH_PUBLISH_RECEIPT",
        "RESEARCH_APPROVED_PDF",
        "RESEARCH_BACKGROUND_TARGET",
        "RESEARCH_RECOVERY_PROFILE",
        "RESEARCH_INPUT_TITLE",
        "RESEARCH_INPUT_DOI",
    ):
        env.pop(k, None)
    env.update(
        RESEARCH_CLEF_MODE=opts["clef"],
        RESEARCH_EVIDENCE_CHARS=str(opts["budget"]),
        RESEARCH_DRAFT_MODE="evidence",
        RESEARCH_LOCK_HELD="1",
    )

    def run(args, out, timeout=900):
        with out.open("xb") as dst, (root / "errors.log").open("ab") as err:
            proc = subprocess.Popen(
                args,
                stdout=dst,
                stderr=err,
                start_new_session=True,
                env=env,
                cwd=s.ROOT,
            )
            deadline = time.monotonic() + timeout
            try:
                while proc.poll() is None:
                    with s.db() as c:
                        if (
                            c.execute(
                                "SELECT state FROM jobs WHERE id=?", (jid,)
                            ).fetchone()[0]
                            == "stopping"
                        ):
                            raise InterruptedError
                    if time.monotonic() > deadline:
                        raise TimeoutError
                    time.sleep(0.4)
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                    try:
                        proc.wait(4)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
            if proc.returncode:
                raise ValueError("Command failed · exit " + str(proc.returncode))

    if op == "sync":
        run(
            ["scholar-alerts", "sync", "--days-back", str(opts["days"])],
            root / "sync.json",
        )
        return "Sync finished"
    if op == "url":
        url = url_ok(opts["url"])
        if opts.get("title"):
            env.update(
                RESEARCH_INPUT_TITLE=opts["title"], RESEARCH_INPUT_DOI=opts["doi"]
            )
    if op == "batch":
        rows = selection.choose(opts["count"], sections=opts.get("sections", False))
        if not rows:
            raise ValueError("No selected DOI articles")
        for r in rows:
            url_ok(r["url"])
        (root / "input.json").write_text(json.dumps(rows))
    for key in ["research-llm"] + (["clef2-llm"] if opts["clef"] == "required" else []):
        if not busy(states(), key):
            if not opts["warm"]:
                raise ValueError("Start " + key + " first")
            model("start", key, cancel_job_id=jid)
        for _ in range(150):
            with s.db() as c:
                if (
                    c.execute("SELECT state FROM jobs WHERE id=?", (jid,)).fetchone()[0]
                    == "stopping"
                ):
                    raise InterruptedError
            if health(MODELS[key][1]):
                break
            time.sleep(1)
        else:
            raise ValueError("Readiness timeout for " + key)
    if op == "statements":
        folder, _ = s.card(opts["card"])
        out = root / "statements.json"
        run([sys.executable, s.PIPE / "evals/statements.py", folder], out, 3600)
        count = extracts.register(opts["card"], out)
        return f"{count} statements · review #{opts['card']}"
    tool = s.PIPE / "bin/research-test"
    if op == "batch":

        def register_partial():
            results_path = root / "batch/results.jsonl"
            if not results_path.is_file():
                return [], 0
            rows = []
            for line in results_path.read_text().splitlines():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
            imported = 0
            for r in rows:
                case_dir = root / "batch" / f"case{r['case']:03d}"
                if opts.get("sections"):
                    if (
                        r.get("outcome") == "suggestions"
                        and (case_dir / "sections/suggestions.json").is_file()
                    ):
                        try:
                            samples.register(case_dir / "sections")
                            imported += 1
                        except ValueError:
                            pass
                elif r.get("outcome") == "candidate" and (case_dir / "trial").is_dir():
                    try:
                        s.register(case_dir / "trial", f"Job {jid}")
                        imported += 1
                    except ValueError:
                        pass
            return rows, imported

        try:
            run(
                [
                    sys.executable,
                    s.PIPE / "evals/intake.py",
                    root / "input.json",
                    root / "batch",
                    "--clef",
                    opts["clef"],
                    *(["--triage"] if opts["triage"] else []),
                    *(["--sections"] if opts.get("sections") else []),
                    *(
                        ["--ranking", opts["ranking"]]
                        if opts.get("ranking", "current") != "current"
                        else []
                    ),
                    *(["--limit", str(opts["limit"])] if opts.get("limit") else []),
                    *(["--second-look"] if opts.get("second_look") else []),
                    *(["--cleanup"] if opts.get("cleanup") else []),
                    *(["--recover-abstracts"] if opts.get("recover_abstracts") else []),
                ],
                root / "batch.log",
                opts["count"] * 800,
            )
        finally:
            rows, imported = register_partial()
        if opts.get("sections"):
            return f"{len(rows)} articles · {imported} extraction samples"
        return f"{len(rows)} articles · {imported} candidates"
    if op == "retry":
        original = s.STATE / "trial" / f"case{opts['case']:03d}" / "input.json"
        if not original.is_file():
            raise ValueError("No verified capture")
        run(
            [
                sys.executable,
                s.PIPE / "evals/contributions.py",
                original,
                root / "attempts",
                "--recover",
                "--from-hold",
                original.parent / "trial",
                "--extra",
                str(opts["extra"]),
            ],
            root / "retry.json",
            3600,
        )
        results = [
            json.loads(l)
            for l in (root / "attempts/results.jsonl").read_text().splitlines()
        ]
        for r in results:
            if r.get("exit") != 0:
                raise ValueError("Attempt failed")
            if r["outcome"] == "candidate":
                s.register(root / "attempts" / r["folder"], f"Job {jid}")
        return " · ".join(r["outcome"] for r in results)
    if op == "check":
        with s.db() as c:
            row = c.execute(
                "SELECT card,data FROM decisions d WHERE id=? AND id=(SELECT max(id) FROM decisions WHERE card=d.card)",
                (opts["version"],),
            ).fetchone()
        if row is None:
            raise ValueError("Superseded review")
        folder, _ = s.card(row["card"])
        review = json.loads(row["data"])
        if review["decision"] != "accept":
            raise ValueError("Requires an accepted review")
        plan, _ = s.desk.revision(folder, review)
        (root / "plan.json").write_text(json.dumps(plan))
        shutil.copyfile(folder / "packet.json", root / "packet.json")
        env["RESEARCH_REPLAY_PLAN"] = str(root / "plan.json")
        args = ["--replay", root / "packet.json"]
    else:
        args = [*(["--background"] if opts["background"] else []), url]
    out = root / "draft"
    out.mkdir()
    env["RESEARCH_ARTICLE_DIR"] = str(out)
    run([tool, *args], out / "stdout.json")
    result = s.read(out / "stdout.json", {})["result"]
    if result.get("published") or result.get("pr_url"):
        raise ValueError("Unexpected publication flag")
    if result["action"] == "skip":
        return result["disposition"]
    if op == "check":
        if s.read(out / "plan.json")["bullets"] != plan["bullets"]:
            raise ValueError("Recheck changed wording")
        s.desk.card(out, s.CONTENT)
        return "Rechecked · passed"
    s.register(out, f"Job {jid}")
    return "candidate"


def queue_once(sync_only=False):
    with s.db() as c:
        if c.execute(
            "SELECT value FROM flags WHERE name='paused' AND value=1"
        ).fetchone():
            return
        if sync_only:
            job = c.execute(
                "SELECT * FROM jobs WHERE state='queued' AND json_extract(options,'$.op')='sync' ORDER BY id LIMIT 1"
            ).fetchone()
        else:
            job = c.execute(
                "SELECT * FROM jobs WHERE state='queued' ORDER BY id LIMIT 1"
            ).fetchone()
        if not job:
            return
        if not c.execute(
            "UPDATE jobs SET state='running',started=? WHERE id=? AND state='queued'",
            (time.time(), job["id"]),
        ).rowcount:
            return
    state = "finished"
    try:
        outcome = execute(job)
    except InterruptedError:
        state, outcome = "cancelled", "Stopped"
    except Exception as exc:  # noqa: BLE001 - terminate only this job and record the exception class
        state = "failed"
        outcome = str(exc)[:120] if type(exc) is ValueError else type(exc).__name__
    with s.db() as c:
        c.execute(
            "UPDATE jobs SET state=?,outcome=?,finished=? WHERE id=?",
            (state, outcome, time.time(), job["id"]),
        )


def lock(stack):
    for p in [
        s.STATE / "inference.lock",
        Path(os.getenv("XDG_RUNTIME_DIR", "/tmp")) / "research-autopilot.lock",
    ]:
        f = stack.enter_context(p.open("a"))
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def worker(end):
    last_trial_sig = None
    while not end.wait(2):
        try:
            trial_path = s.STATE / "trial/results.jsonl"
            sig = None
            if trial_path.is_file():
                st = trial_path.stat()
                sig = (st.st_mtime_ns, st.st_size)
            if sig != last_trial_sig:
                s.import_trial()
                last_trial_sig = sig
        except Exception as error:  # noqa: BLE001 - a broken artifact must not stop the worker
            print("Import:", type(error).__name__, flush=True)
        try:
            queue_once(sync_only=True)
        except Exception as error:  # noqa: BLE001
            print("SyncWorker:", type(error).__name__, flush=True)
        try:
            with ExitStack() as stack:
                lock(stack)
                queue_once()
        except BlockingIOError:
            pass
        except Exception as error:  # noqa: BLE001 - a broken artifact must not stop the worker
            print("Worker:", type(error).__name__, flush=True)
