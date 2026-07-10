"""标书撰写系统 — 企业级 Web 后端

完整 12 步标书生成流程，实时流式进度推送。

启动：
    cd bid-skill
    python web/backend.py
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi import FastAPI, Request, UploadFile, Form, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

app = FastAPI(title="标书撰写系统", version="3.0")

# ── 目录 ──
WORKSPACE_DIR = PROJECT_ROOT / "workspace"
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
(SCRIPT_DIR / "templates").mkdir(parents=True, exist_ok=True)
UPLOAD_DIR = WORKSPACE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
CAPABILITY_MANIFEST = PROJECT_ROOT / "configs" / "capability_manifest.json"

app.mount("/static", StaticFiles(directory=str(SCRIPT_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(SCRIPT_DIR / "templates"))

# ── SQLite ──
DB_PATH = WORKSPACE_DIR / "tasks.db"

def _init_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY, project_name TEXT, status TEXT DEFAULT 'created',
            stage TEXT DEFAULT '', progress INTEGER DEFAULT 0, message TEXT DEFAULT '',
            created_at TEXT, updated_at TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS task_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT,
            timestamp TEXT, level TEXT DEFAULT 'info', stage TEXT DEFAULT '',
            message TEXT, FOREIGN KEY (task_id) REFERENCES tasks(id)
        )
    """)
    conn.commit()
    conn.close()

_init_db()

def _db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn

# ── WebSocket ──
ws_connections: dict[str, list[WebSocket]] = {}
ws_lock = threading.Lock()
# 每个 WebSocket 的写入锁，防止 Windows ProactorEventLoop 并发写入断言失败
_ws_write_locks: dict[int, asyncio.Lock] = {}


def _get_write_lock(ws: WebSocket) -> asyncio.Lock:
    """获取或创建 WebSocket 写入锁。"""
    ws_id = id(ws)
    if ws_id not in _ws_write_locks:
        _ws_write_locks[ws_id] = asyncio.Lock()
    return _ws_write_locks[ws_id]


async def _push(task_id: str, data: dict):
    with ws_lock:
        conns = ws_connections.get(task_id, [])[:]
    dead = []
    for ws in conns:
        lock = _get_write_lock(ws)
        async with lock:
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
    for ws in dead:
        with ws_lock:
            if task_id in ws_connections and ws in ws_connections[task_id]:
                ws_connections[task_id].remove(ws)
        _ws_write_locks.pop(id(ws), None)

# ── 日志 + 进度 ──

def _add_log(task_id: str, level: str, message: str, stage: str = ""):
    ts = datetime.now(timezone.utc).isoformat()
    conn = _db()
    conn.execute(
        "INSERT INTO task_logs (task_id, timestamp, level, stage, message) VALUES (?,?,?,?,?)",
        (task_id, ts, level, stage, message),
    )
    conn.commit()
    conn.close()

def _update_task(task_id: str, **kw):
    kw["updated_at"] = datetime.now(timezone.utc).isoformat()
    sets = ", ".join(f"{k} = ?" for k in kw)
    vals = list(kw.values())
    conn = _db()
    conn.execute(f"UPDATE tasks SET {sets} WHERE id = ?", vals + [task_id])
    conn.commit()
    conn.close()

async def _progress(task_id: str, stage: str, message: str, percent: int, **extra):
    _update_task(task_id, stage=stage, message=message, progress=percent)
    _add_log(task_id, "info", message, stage)
    await _push(task_id, {
        "type": "progress",
        "task_id": task_id,
        "stage": stage,
        "message": message,
        "percent": percent,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **extra,
    })

def _get_event_loop():
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop

# ── 素材库路径 ──

def _find_material_manifest() -> str | None:
    candidates = [
        PROJECT_ROOT.parent / "素材库" / "图片素材库skill" / "manifest.json",
        PROJECT_ROOT.parent.parent / "素材库" / "图片素材库skill" / "manifest.json",
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    return None

# ── 流式子进程（边跑边推送）──

async def _stream_script(task_id: str, stage: str, script: str, args: list[str],
                         timeout: int = 300, label: str = ""):
    """运行脚本并实时推送 stdout 逐行到前端。"""
    label = label or script
    cmd = [sys.executable, str(PROJECT_ROOT / "scripts" / script)] + args
    env = {**os.environ, "PYTHONIOENCODING": "utf-8",
           "PYTHONUTF8": "1"}

    await _progress(task_id, stage, f"[{label}] 启动中...",
                     _get_stage_percent(stage, "start"))

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(PROJECT_ROOT),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

        lines_out = []
        async for raw in proc.stdout:
            for enc in ["utf-8", "gbk", "latin-1"]:
                try:
                    line = raw.decode(enc).rstrip()
                    break
                except UnicodeDecodeError:
                    continue
            else:
                continue
            if line:
                lines_out.append(line)
                # 实时推送 stdout 行
                await _push(task_id, {
                    "type": "log_line",
                    "task_id": task_id,
                    "stage": stage,
                    "level": "stdout",
                    "message": line,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })

        # 读取 stderr
        stderr_text = ""
        async for raw in proc.stderr:
            for enc in ["utf-8", "gbk", "latin-1"]:
                try:
                    stderr_text += raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue

        await proc.wait()

        ok = proc.returncode == 0
        stdout_full = "\n".join(lines_out[-500:])

        if ok:
            await _progress(task_id, stage,
                            f"[{label}] 完成 ({len(lines_out)} 行输出)",
                            _get_stage_percent(stage, "done"))
            _add_log(task_id, "info", f"{label} 完成", stage)
        else:
            err_tail = (stderr_text.strip() or stdout_full)[:300]
            _update_task(task_id, stage=stage, message=f"[{label}] 失败: {err_tail}")
            _add_log(task_id, "error", f"{label} 失败 (exit={proc.returncode}): {err_tail}", stage)
            await _push(task_id, {
                "type": "log_line", "task_id": task_id,
                "stage": stage, "level": "error",
                "message": f"[错误] {label} 退出码={proc.returncode}: {err_tail}",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })

        return {
            "ok": ok,
            "returncode": proc.returncode,
            "stdout": stdout_full,
            "stderr": stderr_text.strip(),
        }

    except Exception as e:
        _add_log(task_id, "error", f"{label} 异常: {e}", stage)
        await _push(task_id, {
            "type": "log_line", "task_id": task_id,
            "stage": stage, "level": "error",
            "message": f"[异常] {label}: {e}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": str(e)}


def _get_stage_percent(stage: str, sub: str) -> int:
    """根据阶段和子步骤估算进度。"""
    base = {
        "parsing": 0, "planning": 10, "awaiting_confirm": 25,
        "executing": 30, "reviewing": 85, "packaging": 95, "done": 100,
    }
    offset = {"start": 0, "running": 4, "done": 8}
    return min(base.get(stage, 0) + offset.get(sub, 0), 100)


# ──────────────────────────────────────────────
#  全流程管道（流式异步）
# ──────────────────────────────────────────────

def start_pipeline(task_id: str, tender_path: str, task_dir: Path):
    """在线程中启动异步管道。"""
    loop = _get_event_loop()

    async def _run():
        manifest = _find_material_manifest()
        try:
            # ═══ 步骤 1: 解析 ═══
            await _progress(task_id, "parsing", "正在解析招标文件...", 2)
            tender_json = task_dir / "tender_parsed.json"
            r = await _stream_script(task_id, "parsing", "tender_parser.py",
                                     [tender_path, "--output", str(tender_json)],
                                     timeout=120, label="tender_parser")
            if not r["ok"]:
                raise RuntimeError(f"解析失败: {r['stderr'][:200]}")

            tp = json.loads(tender_json.read_text(encoding="utf-8"))
            ch = len(tp.get("chapters", []))
            tb = len(tp.get("template_blocks", []))
            await _progress(task_id, "parsing",
                            f"解析完成: {ch} 个章节, {tb} 个模板块", 8)

            # ═══ 步骤 2: Plan Agent ═══
            await _progress(task_id, "planning", "Plan Agent 正在分析标书结构 (调用 DeepSeek API)...", 12)
            plan_json = task_dir / "execution_plan.json"
            plan_args = [
                "--tender-parsed", str(tender_json),
                "--capability-manifest", str(CAPABILITY_MANIFEST),
                "--output", str(plan_json),
            ]
            r = await _stream_script(task_id, "planning", "step_0_plan.py",
                                     plan_args, timeout=300, label="Plan Agent")

            if r["ok"] and plan_json.exists():
                plan = json.loads(plan_json.read_text(encoding="utf-8"))
                ep = plan.get("execution_plan", {})
                items = ep.get("bid_items", [])
                gaps = ep.get("capability_gaps", [])
                sec_cnt = sum(len(it.get("sections", [])) for it in items)
                matched = sum(1 for it in items for s in it.get("sections", [])
                              if s.get("action") == "use_existing_builder")
                await _progress(task_id, "planning",
                                f"Plan Agent 完成: {len(items)} 标项, {sec_cnt} 章节, "
                                f"{matched} 匹配, {len(gaps)} 缺口",
                                20)
            else:
                await _progress(task_id, "planning",
                                f"Plan Agent 异常 (将继续): {r['stderr'][:100]}", 20)
                _add_log(task_id, "warning", f"Plan Agent: {r['stderr'][:300]}", "planning")

            # ═══ 步骤 3: 待确认 ═══
            plan_info = f"{sec_cnt} 章节, {matched} 匹配, {len(gaps)} 缺口" if plan_json.exists() else "需人工确认"
            await _progress(task_id, "awaiting_confirm",
                            f"执行计划已就绪 — {plan_info}。请确认后继续", 25)
            _update_task(task_id, status="awaiting_confirm")

        except Exception as e:
            _update_task(task_id, status="failed", stage="failed", message=str(e)[:200])
            _add_log(task_id, "error", f"管道异常: {traceback.format_exc()[-500:]}")
            await _push(task_id, {"type": "error", "task_id": task_id, "message": str(e)})

    loop.run_until_complete(_run())


async def _run_continuation(task_id: str, gap_actions: dict | None = None):
    """用户确认后继续步骤 4-12。"""
    task_dir = WORKSPACE_DIR / task_id
    tender_json = task_dir / "tender_parsed.json"
    plan_json = task_dir / "execution_plan.json"
    manifest = _find_material_manifest()

    async def _push_msg(data):
        await _push(task_id, data)

    try:
        # 更新缺口策略
        if gap_actions and plan_json.exists():
            plan = json.loads(plan_json.read_text(encoding="utf-8"))
            for item in plan.get("execution_plan", {}).get("bid_items", []):
                for s in item.get("sections", []):
                    sid = s.get("section_id", "")
                    if sid in gap_actions:
                        s["fallback_mode"] = gap_actions[sid]
            plan_json.write_text(json.dumps(plan, ensure_ascii=False, indent=2),
                                 encoding="utf-8")

        _update_task(task_id, status="executing", stage="executing")

        # 找招标文件
        tender_files = list(UPLOAD_DIR.glob(f"{task_id}_*.docx")) + list(task_dir.glob("*.docx"))
        if not tender_files:
            raise RuntimeError("找不到招标文件 .docx")
        tender_path = str(tender_files[0])

        # ═══ 步骤 4-5: 素材匹配 ═══
        await _progress(task_id, "executing", "正在生成需求规格书骨架...", 32)
        skeleton = task_dir / "requirements_spec_skeleton.json"
        r = await _stream_script(task_id, "executing", "generate_requirements_skeleton.py",
                                 ["--tender-parsed", str(tender_json), "--output", str(skeleton)],
                                 timeout=60, label="generate_skeleton")

        req_spec = task_dir / "requirements_spec.json"
        await _progress(task_id, "executing", "正在逐章节填充需求规格书 (调用 DeepSeek API)...", 36)
        r = await _stream_script(task_id, "executing", "fill_requirements_by_section.py",
                                 ["--tender-parsed", str(tender_json),
                                  "--skeleton", str(skeleton),
                                  "--output", str(req_spec),
                                  "--concurrency", "3"],
                                 timeout=300, label="fill_requirements")

        if not r["ok"]:
            await _progress(task_id, "executing",
                            f"[fill_requirements] 验证失败，流程中止。请检查招标文件解析结果。",
                            36)
            raise RuntimeError(
                f"需求规格书填充失败 (exit={r['returncode']}): "
                f"{(r['stderr'] or r['stdout'])[-500:]}"
            )

        if not req_spec.exists():
            raise RuntimeError("fill_requirements 未产出 requirements_spec.json")

        # 基础数据
        basic_info = task_dir / "basic_info.json"
        tp = json.loads(tender_json.read_text(encoding="utf-8"))
        pi = tp.get("project_info", tp)
        basic_info.write_text(json.dumps({
            "project_name": pi.get("project_name", ""),
            "bid_no": pi.get("bid_no", ""),
            "purchaser": pi.get("purchaser", ""),
            "deadline": pi.get("deadline", ""),
            "budget": pi.get("budget", 0),
            "sign_date": "", "bond_amount": "", "amount": "",
            "amount_upper": "", "contract_period": "",
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        # materials.json
        materials = task_dir / "materials.json"
        materials.write_text(json.dumps({"attachments": {}, "validation_summary": {}},
                                        ensure_ascii=False, indent=2), encoding="utf-8")
        # search_config.json
        sc = task_dir / "search_config.json"
        sc.write_text(json.dumps({
            "section_material_mapping": [],
            "parse_run_id": tp.get("parse_run_id", ""),
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        # ═══ 步骤 6-7: 内容撰写 ═══
        await _progress(task_id, "executing", "正在逐章节撰写标书内容 (调用 DeepSeek API)...", 50)
        co = task_dir / "content_overrides.json"
        r = await _stream_script(task_id, "executing", "compose_content_by_section.py",
                                 ["--requirements-spec", str(req_spec),
                                  "--tender-parsed", str(tender_json),
                                  "--output-overrides", str(co),
                                  "--output-materials", str(materials),
                                  "--concurrency", "3"],
                                 timeout=600, label="compose_content")

        await _progress(task_id, "executing", "内容撰写完成，准备运行管道...", 70)

        if not manifest:
            await _push_msg({"type": "log_line", "task_id": task_id,
                             "stage": "executing", "level": "warning",
                             "message": "[警告] 未找到素材库 manifest.json，跳过素材匹配",
                             "timestamp": datetime.now(timezone.utc).isoformat()})

        # ═══ 步骤 9: 管道 ═══
        await _progress(task_id, "executing", "正在门禁检查...", 75)
        r = await _stream_script(task_id, "executing", "pre_pipeline_check.py",
                                 ["--output-dir", str(task_dir)],
                                 timeout=30, label="pre_pipeline_check")

        await _progress(task_id, "executing", "正在渲染标书 docx...", 80)
        pipe_args = [
            "--tender-path", tender_path,
            "--requirements-spec", str(req_spec),
            "--search-config", str(sc),
            "--materials", str(materials),
            "--content-overrides", str(co),
            "--basic-info", str(basic_info),
            "--manifest", manifest or "",
            "--output-dir", str(task_dir),
            "--skip-parse",
        ]
        r = await _stream_script(task_id, "executing", "run_bid_pipeline.py",
                                 pipe_args, timeout=600, label="run_bid_pipeline")

        # ═══ 步骤 10-12: 审核 + 打包 ═══
        await _progress(task_id, "reviewing", "正在审核标书质量...", 88)
        r = await _stream_script(task_id, "reviewing", "post_pipeline_check.py",
                                 ["--output-dir", str(task_dir)],
                                 timeout=30, label="post_pipeline_check")

        await _progress(task_id, "packaging", "正在打包产物...", 95)

        gen_docx = task_dir / "generated_bid.docx"
        sz = gen_docx.stat().st_size / 1024 if gen_docx.exists() else 0
        summary = f"标书生成完成！产物: generated_bid.docx ({sz:.1f} KB)" if sz else "标书生成完成（产物待检查）"

        await _progress(task_id, "done", summary, 100)
        _update_task(task_id, status="completed", stage="done", message=summary, progress=100)
        await _push_msg({"type": "complete", "task_id": task_id, "message": summary})

    except Exception as e:
        _update_task(task_id, status="failed", stage="failed", message=str(e)[:200])
        _add_log(task_id, "error", f"管道异常: {traceback.format_exc()[-500:]}")
        await _push_msg({"type": "error", "task_id": task_id, "message": str(e)})


# ──────────────────────────────────────────────
#  API 路由
# ──────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")

@app.get("/api/tasks")
async def list_tasks(status: str = "", page: int = 1, limit: int = 50):
    conn = _db()
    q = "SELECT * FROM tasks"
    params = []
    if status:
        q += " WHERE status = ?"
        params.append(status)
    q += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params += [limit, (page - 1) * limit]
    rows = conn.execute(q, params).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    conn.close()
    return {"tasks": [dict(r) for r in rows], "total": total, "page": page}

@app.get("/api/tasks/{task_id}")
async def get_task(task_id: str):
    conn = _db()
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if not row:
        conn.close()
        return JSONResponse({"error": "任务不存在"}, status_code=404)
    logs = conn.execute(
        "SELECT * FROM task_logs WHERE task_id = ? ORDER BY id ASC LIMIT 300",
        (task_id,),
    ).fetchall()
    conn.close()
    task_dir = WORKSPACE_DIR / task_id
    files = []
    if task_dir.exists():
        for f in task_dir.rglob("*"):
            if f.is_file() and f.suffix not in (".pyc",):
                files.append({
                    "name": f.name,
                    "path": str(f.relative_to(task_dir)),
                    "size": f.stat().st_size,
                })
    return {**dict(row), "logs": [dict(l) for l in logs], "files": files}

@app.post("/api/tasks")
async def create_task(project_name: str = Form(""), file: UploadFile | None = None):
    task_id = f"task_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    task_dir = WORKSPACE_DIR / task_id
    task_dir.mkdir(parents=True, exist_ok=True)

    tender_path = None
    if file and file.filename:
        if not project_name:
            project_name = Path(file.filename).stem
        safe = file.filename.replace(" ", "_")
        dest = task_dir / safe
        content = await file.read()
        dest.write_bytes(content)
        tender_path = dest
        # also save in uploads
        (UPLOAD_DIR / f"{task_id}_{safe}").write_bytes(content)

    if not project_name:
        project_name = f"任务_{task_id[:8]}"

    ts = datetime.now(timezone.utc).isoformat()
    conn = _db()
    conn.execute(
        "INSERT INTO tasks (id, project_name, status, stage, progress, message, created_at, updated_at) "
        "VALUES (?, ?, 'created', '', 0, '', ?, ?)",
        (task_id, project_name, ts, ts),
    )
    conn.commit()
    conn.close()

    if tender_path:
        threading.Thread(target=start_pipeline, args=(task_id, str(tender_path), task_dir), daemon=True).start()

    return {"task_id": task_id, "project_name": project_name}

@app.delete("/api/tasks/{task_id}")
async def delete_task(task_id: str):
    shutil.rmtree(WORKSPACE_DIR / task_id, ignore_errors=True)
    conn = _db()
    conn.execute("DELETE FROM task_logs WHERE task_id = ?", (task_id,))
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()
    return {"deleted": True}

@app.get("/api/tasks/{task_id}/download/{filename:path}")
async def download_file(task_id: str, filename: str):
    fp = WORKSPACE_DIR / task_id / filename
    return FileResponse(str(fp), filename=Path(filename).name) if fp.exists() else JSONResponse({"error": "不存在"}, 404)

@app.post("/api/tasks/{task_id}/confirm")
async def confirm_plan(task_id: str, payload: dict | None = None):
    conn = _db()
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    conn.close()
    if not row:
        return JSONResponse({"error": "不存在"}, 404)
    if row["status"] != "awaiting_confirm":
        return JSONResponse({"error": f"状态为 {row['status']}"}, 400)

    gap = (payload or {}).get("gap_actions", {})

    def _cont():
        loop = _get_event_loop()
        loop.run_until_complete(_run_continuation(task_id, gap))

    threading.Thread(target=_cont, daemon=True).start()
    return {"task_id": task_id, "status": "continuing"}

@app.get("/api/tasks/{task_id}/plan")
async def get_plan(task_id: str):
    p = WORKSPACE_DIR / task_id / "execution_plan.json"
    if not p.exists():
        return JSONResponse({"error": "未生成"}, 404)
    return json.loads(p.read_text(encoding="utf-8"))

@app.put("/api/tasks/{task_id}/plan/gaps")
async def update_gaps(task_id: str, payload: dict):
    p = WORKSPACE_DIR / task_id / "execution_plan.json"
    if not p.exists():
        return JSONResponse({"error": "不存在"}, 404)
    plan = json.loads(p.read_text(encoding="utf-8"))
    ga = payload.get("gap_actions", {})
    for item in plan.get("execution_plan", {}).get("bid_items", []):
        for s in item.get("sections", []):
            if s.get("section_id") in ga:
                s["fallback_mode"] = ga[s["section_id"]]
    p.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"updated": len(ga)}

@app.get("/api/tasks/{task_id}/quality")
async def quality(task_id: str):
    for fn in ["quality_report.json", "review_checklist.json"]:
        p = WORKSPACE_DIR / task_id / fn
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return JSONResponse({"error": "未生成"}, 404)

@app.get("/api/capabilities")
async def capabilities():
    if not CAPABILITY_MANIFEST.exists():
        return JSONResponse({"error": "未生成"}, 404)
    return json.loads(CAPABILITY_MANIFEST.read_text(encoding="utf-8"))

@app.get("/api/gaps")
async def gaps():
    gp = PROJECT_ROOT / "configs" / "capability_gaps.jsonl"
    if not gp.exists():
        return {"gaps": [], "total": 0}
    all_gaps = [json.loads(l) for l in gp.read_text(encoding="utf-8").splitlines() if l.strip()]
    return {"total": len(all_gaps), "ready": [g for g in all_gaps if g.get("status") == "ready_for_development"], "all": all_gaps}

@app.post("/api/gaps/{name}/scaffold")
async def scaffold(name: str):
    r = await _stream_script("system", "gaps", "generate_builder_scaffold.py",
                              ["generate", "--gap-name", name], timeout=60, label="scaffold")
    return r

@app.get("/api/materials")
async def materials(query: str = "", page: int = 1):
    manifest = _find_material_manifest()
    if not manifest:
        return {"materials": [], "message": "未找到素材库 manifest.json"}
    return {"materials": [], "message": f"素材库已就绪, manifest: {manifest}"}

@app.websocket("/ws/tasks/{task_id}")
async def ws_task(ws: WebSocket, task_id: str):
    await ws.accept()
    with ws_lock:
        ws_connections.setdefault(task_id, []).append(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        with ws_lock:
            try:
                ws_connections.get(task_id, []).remove(ws)
            except ValueError:
                pass

# ── 启动 ──
if __name__ == "__main__":
    import uvicorn
    print("=" * 60)
    print("  标书撰写系统 v3.0 — 流式进度版")
    print(f"  http://localhost:8000")
    print("=" * 60)
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")
