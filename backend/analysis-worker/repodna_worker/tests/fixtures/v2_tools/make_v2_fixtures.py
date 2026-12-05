#!/usr/bin/env python3
"""Generate the hand-made ParsedFile v2 fixtures (Phase 2, task 1).

Run:  python make_v2_fixtures.py
Writes: ../parsed_files/*_v2.json (next to the v1 fixtures) and expected_v2.json (next to this script).

The v1 fixtures are NOT touched. Every v2 file is a superset of v1, so the
Phase 1 loader (ParsedFile.from_dict) still reads these files.
"""
import hashlib
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE.parent / "parsed_files"


def h(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class File:
    def __init__(self, path, lang, loc, comments=0):
        self.path, self.lang, self.loc, self.comments = path, lang, loc, comments
        self.imports, self.funcs, self.calls, self.classes = [], [], [], []

    def imp(self, module, names=(), rel=False, level=0):
        self.imports.append({"module": module, "names": list(names),
                             "is_relative": rel, "level": level})
        return self

    def fn(self, name, start, loc, params=(), norm=None, exact=None,
           nesting=1, chain=0, comments=0, tokens=None):
        params = list(params)
        # Unique by default, so only deliberately shared bodies become duplicates.
        norm = norm if norm is not None else f"{self.path}:{name}:norm"
        exact = exact if exact is not None else f"{self.path}:{name}:exact"
        self.funcs.append({
            "name": name, "start_line": start, "end_line": start + loc, "loc": loc,
            "params": params, "param_count": len(params),
            "comment_lines": comments,
            "body_hash": h(norm), "body_hash_exact": h(exact),
            "body_token_count": tokens if tokens is not None else loc * 7,
            "max_typecheck_chain": chain, "max_nesting": nesting,
        })
        return self

    def call(self, name, line, caller=None, receiver=None):
        self.calls.append({"name": name, "start_line": line,
                           "caller": caller, "receiver": receiver})
        return self

    def cls(self, name, start, loc, bases=(), methods=(), attributes=(), ctor_calls=()):
        self.classes.append({
            "name": name, "start_line": start, "end_line": start + loc, "loc": loc,
            "bases": list(bases), "methods": list(methods),
            "attributes": list(attributes), "ctor_calls": list(ctor_calls),
        })
        return self

    def to_dict(self):
        return {
            "path": self.path, "language": self.lang, "loc": self.loc,
            "imports": self.imports, "functions": self.funcs,
            "classes": [{k: c[k] for k in ("name", "start_line", "end_line", "loc")}
                        for c in self.classes],
            "calls": self.calls, "comment_lines": self.comments,
            "class_details": [{k: c[k] for k in ("name", "start_line", "end_line", "bases",
                                                 "methods", "attributes", "ctor_calls")}
                              for c in self.classes],
        }


# ---- shared bodies: these create the planted duplicates -------------------
EXACT_DUP = "def format_name(first, last): return (first.strip().title() + ' ' + last.strip().title()).strip()"
EXACT_DUP_NORM = "def ID(ID, ID): return (ID.ID().ID() + ' ' + ID.ID().ID()).ID()"

PY_NEAR_NORM = "def ID(ID): ID = ID.ID().ID(); if '@' not in ID: return False; return ID.ID('@')[1].ID('.') > 0"
PY_NEAR_A = "def validate_email(value): v = value.strip().lower(); if '@' not in v: return False; return v.split('@')[1].count('.') > 0"
PY_NEAR_B = "def check_email(addr): a = addr.strip().lower(); if '@' not in a: return False; return a.split('@')[1].count('.') > 0"

MVC_NEAR_NORM = "def ID(ID): rows = []; for ID in ID: rows.append('<tr>' + ID + '</tr>'); return ''.join(rows)"
MVC_NEAR_A = "def render_table(items): rows = []; for i in items: rows.append('<tr>' + i + '</tr>'); return ''.join(rows)"
MVC_NEAR_B = "def render_grid(cells): rows = []; for c in cells: rows.append('<tr>' + c + '</tr>'); return ''.join(rows)"

JS_NEAR_NORM = "function ID(ID) { const ID = new Date(ID); return ID.ID() + '-' + ID.ID() + '-' + ID.ID(); }"
JS_NEAR_A = "function formatDate(d) { const dt = new Date(d); return dt.getFullYear() + '-' + dt.getMonth() + '-' + dt.getDate(); }"
JS_NEAR_B = "function formatTime(t) { const tm = new Date(t); return tm.getHours() + '-' + tm.getMinutes() + '-' + tm.getSeconds(); }"


# ---- 1. layered_app_v2 ----------------------------------------------------
def layered():
    main = (File("app/main.py", "python", 12, 1)
            .imp("app.controllers.user_controller", ["create_app"])
            .fn("main", 5, 6))

    ctrl = (File("app/controllers/user_controller.py", "python", 40, 3)
            .imp("app.services.user_service", ["UserService"])
            .imp("app.utils.strings", ["format_name"])
            .imp("app.utils.formatters", ["render_label"])
            .imp("app.utils.validators", ["validate_email"])
            .fn("get_user", 8, 6, ["user_id"])
            .fn("create_user_endpoint", 18, 12, ["payload"], nesting=2)
            .fn("create_app", 34, 5)
            .call("get_user", 10, "get_user", "service")
            .call("create_account", 24, "create_user_endpoint", "service"))

    names = ["get_user", "update_email", "delete_user", "list_users", "activate",
             "deactivate", "reset_password", "change_plan", "send_welcome",
             "send_invoice", "export_csv", "import_csv", "audit", "lock", "unlock",
             "merge_accounts", "count_active", "find_by_email", "refresh_token"]
    svc = (File("app/services/user_service.py", "python", 290, 12)
           .imp("flask", ["jsonify"])             # controller-layer concern
           .imp("sqlalchemy", ["select"])         # data-layer concern
           .imp("app.repositories.user_repository", ["UserRepository"])
           .imp("app.utils.strings", ["format_name"])
           .fn("__init__", 12, 8, ["db"], tokens=40)
           .fn("create_account", 22, 85,
               ["name", "email", "phone", "address", "city", "country", "plan", "referral"],
               nesting=4, comments=4)
           .fn("apply_discount", 110, 20, ["user", "amount"], nesting=2, chain=6)
           .call("UserRepository", 13, "__init__")
           .call("EmailClient", 14, "__init__")
           .call("AuditLogger", 15, "__init__")
           .call("save", 60, "create_account", "repo")
           .call("send", 70, "create_account", "mailer"))
    for i, n in enumerate(names):
        svc.fn(n, 135 + i * 8, 5, ["user_id"])
    attrs = ["_" + a for a in ["db", "repo", "mailer", "logger", "cache", "config", "session",
                               "clock", "queue", "metrics", "flags", "limits", "retries", "timeout"]]
    svc.cls("UserService", 10, 278, methods=["__init__", "create_account", "apply_discount"] + names,
            attributes=attrs, ctor_calls=["UserRepository", "EmailClient", "AuditLogger"])

    repo = (File("app/repositories/user_repository.py", "python", 45, 2)
            .imp("sqlalchemy", ["select"])
            .imp("app.models.user", ["User"])
            .fn("__init__", 8, 3, ["session"])
            .fn("find_by_id", 12, 6, ["user_id"])
            .fn("find_all", 20, 5)
            .fn("save", 27, 6, ["user"])
            .fn("delete", 35, 5, ["user_id"])
            .cls("UserRepository", 6, 40,
                 methods=["__init__", "find_by_id", "find_all", "save", "delete"],
                 attributes=["_session"]))

    model = (File("app/models/user.py", "python", 18, 1)
             .cls("User", 4, 12, attributes=["id", "name", "email"]))

    strings = (File("app/utils/strings.py", "python", 30, 2)
               .fn("format_name", 4, 7, ["first", "last"], norm=EXACT_DUP_NORM, exact=EXACT_DUP, tokens=55)
               .fn("check_email", 14, 9, ["addr"], norm=PY_NEAR_NORM, exact=PY_NEAR_B, tokens=60))
    formatters = (File("app/utils/formatters.py", "python", 25, 1)
                  .fn("format_name", 4, 7, ["first", "last"], norm=EXACT_DUP_NORM, exact=EXACT_DUP, tokens=55)
                  .fn("render_label", 14, 6, ["text"]))
    validators = (File("app/utils/validators.py", "python", 15, 1)
                  .fn("validate_email", 4, 9, ["value"], norm=PY_NEAR_NORM, exact=PY_NEAR_A, tokens=60))
    legacy = (File("app/utils/legacy_helpers.py", "python", 20, 0)   # ORPHAN: nothing imports it
              .fn("old_format", 4, 10, ["value"]))

    tests = (File("tests/test_user_service.py", "python", 100, 0)    # must be skipped by analyzers
             .imp("app.services.user_service", ["UserService"])
             .fn("test_create_account_full", 5, 70, [])
             .fn("test_format_name", 80, 7, [], norm=EXACT_DUP_NORM, exact=EXACT_DUP, tokens=55))

    return [main, ctrl, svc, repo, model, strings, formatters, validators, legacy, tests]


# ---- 2. mvc_app_v2 --------------------------------------------------------
def mvc():
    manage = (File("manage.py", "python", 10, 0)
              .imp("shop.controllers.order_controller", ["run"])
              .fn("main", 3, 5))
    ctrl = (File("shop/controllers/order_controller.py", "python", 90, 4)
            .imp("shop.models.order", ["Order"])
            .imp("shop.views.order_view", ["render_item"])
            .imp("shop.views.report_view", ["render_grid"])
            .fn("run", 6, 5)
            .fn("summarize_order", 14, 12, ["order"])        # feature envy: reaches into `order`
            .fn("build_report", 30, 14,                      # long parameter list
                ["title", "rows", "start", "end", "owner", "format", "locale", "currency", "notes"])
            .fn("process_rows", 50, 30, ["rows"], nesting=6)  # deep nesting
            .call("get_items", 16, "summarize_order", "order")
            .call("get_total", 17, "summarize_order", "order")
            .call("get_discount", 18, "summarize_order", "order")
            .call("get_tax", 19, "summarize_order", "order")
            .call("get_shipping", 20, "summarize_order", "order")
            .call("get_customer", 21, "summarize_order", "order"))
    order = (File("shop/models/order.py", "python", 30, 1)
             .fn("get_items", 6, 4).fn("get_total", 12, 4)
             .cls("Order", 4, 24, methods=["get_items", "get_total"],
                  attributes=["items", "total", "customer"]))
    oview = (File("shop/views/order_view.py", "python", 70, 2)
             .fn("render_item", 5, 25, ["item"], nesting=3, chain=7)   # type-check chain
             .fn("render_table", 40, 9, ["items"], norm=MVC_NEAR_NORM, exact=MVC_NEAR_A, tokens=60))
    rview = (File("shop/views/report_view.py", "python", 25, 1)
             .fn("render_grid", 5, 9, ["cells"], norm=MVC_NEAR_NORM, exact=MVC_NEAR_B, tokens=60))
    old = (File("shop/views/old_view.py", "python", 15, 0)            # ORPHAN
           .fn("render_old", 3, 8, ["data"]))
    return [manage, ctrl, order, oview, rview, old]


# ---- 3. cycle_app_v2 (clean functions, one 3-file import cycle) ----------
def cycle():
    main = (File("cyc/main.py", "python", 8, 0).imp("cyc.a", ["start"]).fn("main", 3, 4))
    a = (File("cyc/a.py", "python", 20, 1).imp("cyc.b", ["step_b"])
         .fn("start", 4, 5).fn("step_a", 12, 5))
    b = (File("cyc/b.py", "python", 20, 1).imp("cyc.c", ["step_c"])
         .fn("step_b", 4, 5).fn("helper_b", 12, 5))
    c = (File("cyc/c.py", "python", 20, 1).imp("cyc.a", ["step_a"])
         .fn("step_c", 4, 5).fn("helper_c", 12, 5))
    return [main, a, b, c]


# ---- 4. microservices_app_v2 (clean, patterns only) ----------------------
def microservices():
    uapp = (File("user_service/app.py", "python", 15, 1)
            .imp("user_service.repository", ["UserRepository"])
            .fn("run", 5, 6))
    urepo = (File("user_service/repository.py", "python", 30, 2)
             .fn("get", 5, 6, ["user_id"]).fn("save", 14, 6, ["user"])
             .cls("UserRepository", 3, 25, methods=["get", "save"], attributes=["users"]))
    oapp = (File("order_service/app.py", "python", 15, 1)
            .imp("order_service.service", ["OrderService"])
            .fn("run", 5, 6))
    osvc = (File("order_service/service.py", "python", 35, 2)
            .imp("order_service.dao", ["OrderDAO"])
            .fn("__init__", 6, 4, ["repo", "notifier"])      # DI: dependencies come in via the constructor
            .fn("place_order", 14, 9, ["order"])
            .cls("OrderService", 4, 30, methods=["__init__", "place_order"],
                 attributes=["_repo", "_notifier"]))
    odao = (File("order_service/dao.py", "python", 40, 2)
            .imp("sqlite3", [])
            .fn("get", 5, 6, ["conn", "order_id"]).fn("insert", 14, 6, ["conn", "order"])
            .fn("update", 22, 6, ["conn", "order"]).fn("delete", 30, 5, ["conn", "order_id"])
            .cls("OrderDAO", 3, 36, methods=["get", "insert", "update", "delete"]))
    return [uapp, urepo, oapp, osvc, odao]


# ---- 5. js_ts_app_v2 ------------------------------------------------------
def js_ts():
    def rel(f, module):
        return f.imp(module, [], rel=True, level=0)

    index = rel(File("src/index.ts", "typescript", 10, 0), "./server").fn("bootstrap", 3, 5)
    server = rel(rel(File("src/server.ts", "typescript", 25, 1), "./routes/users"),
                 "./utils/formatDate").fn("start", 6, 8)
    users = rel(rel(File("src/routes/users.ts", "typescript", 30, 1), "../services/userService"),
                "../utils/formatTime").fn("registerUserRoutes", 5, 12, ["app"])
    svc = (File("src/services/userService.ts", "typescript", 60, 2)
           .imp("@prisma/client", ["PrismaClient"])          # external package
           .fn("constructor", 6, 4, [])
           .fn("formatValue", 14, 18, ["value"], nesting=2, chain=5)   # typeof chain
           .fn("getUser", 36, 6, ["id"])
           .call("PrismaClient", 7, "constructor")
           .call("Mailer", 8, "constructor")
           .cls("UserService", 4, 50, methods=["constructor", "formatValue", "getUser"],
                attributes=["db", "mailer"], ctor_calls=["PrismaClient", "Mailer"]))
    fdate = (File("src/utils/formatDate.js", "javascript", 15, 0)
             .fn("formatDate", 3, 8, ["d"], norm=JS_NEAR_NORM, exact=JS_NEAR_A, tokens=60))
    ftime = (File("src/utils/formatTime.js", "javascript", 15, 0)
             .fn("formatTime", 3, 8, ["t"], norm=JS_NEAR_NORM, exact=JS_NEAR_B, tokens=60))
    unused = (File("src/utils/unused.js", "javascript", 12, 0)   # ORPHAN
              .fn("neverCalled", 2, 6, []))
    test = rel(File("src/__tests__/userService.test.ts", "typescript", 20, 0),
               "../services/userService").fn("testGetUser", 4, 8, [])
    return [index, server, users, svc, fdate, ftime, unused, test]


# ---- 6. clean_app_v2 (must produce NO findings) --------------------------
def clean():
    main = (File("clean/main.py", "python", 12, 1)
            .imp("clean.service", ["ReportService"]).imp("clean.repo", ["ReportRepo"])
            .fn("main", 4, 6))
    service = (File("clean/service.py", "python", 30, 3)
               .imp("clean.repo", ["ReportRepo"])
               .fn("__init__", 5, 3, ["repo"])
               .fn("build", 10, 8, ["report_id"], comments=2)
               .cls("ReportService", 3, 25, methods=["__init__", "build"], attributes=["_repo"]))
    repo = (File("clean/repo.py", "python", 20, 2)
            .fn("fetch", 4, 6, ["report_id"])
            .cls("ReportRepo", 3, 15, methods=["fetch"], attributes=[]))
    tests = (File("tests/test_service.py", "python", 15, 0)
             .imp("clean.service", ["ReportService"]).fn("test_build", 3, 6, []))
    return [main, service, repo, tests]


FIXTURES = {
    "layered_app_v2.json": layered,
    "mvc_app_v2.json": mvc,
    "cycle_app_v2.json": cycle,
    "microservices_app_v2.json": microservices,
    "js_ts_app_v2.json": js_ts,
    "clean_app_v2.json": clean,
}

# What each fixture plants. Keys missing here mean "must be empty".
EXPECTED = {
    "layered_app_v2.json": {
        "god_class": ["UserService"],
        "long_method": ["create_account"],
        "long_param_list": ["create_account"],
        "type_check_chain": ["apply_discount"],
        "ctor_builds_deps": ["UserService"],
        "exact_dup_groups": [["app/utils/formatters.py::format_name", "app/utils/strings.py::format_name"]],
        "near_dup_groups": [["app/utils/strings.py::check_email", "app/utils/validators.py::validate_email"]],
        "orphans": ["app/utils/legacy_helpers.py"],
        "entry_points": ["app/main.py"],
    },
    "mvc_app_v2.json": {
        "long_param_list": ["build_report"],
        "deep_nesting": ["process_rows"],
        "type_check_chain": ["render_item"],
        "feature_envy": ["summarize_order"],
        "near_dup_groups": [["shop/views/order_view.py::render_table", "shop/views/report_view.py::render_grid"]],
        "orphans": ["shop/views/old_view.py"],
        "entry_points": ["manage.py"],
    },
    "cycle_app_v2.json": {
        "cycles": [["cyc/a.py", "cyc/b.py", "cyc/c.py"]],
        "entry_points": ["cyc/main.py"],
    },
    "microservices_app_v2.json": {
        "entry_points": ["order_service/app.py", "user_service/app.py"],
        "patterns": {"repository": ["UserRepository"], "dao": ["OrderDAO"], "di": ["OrderService"]},
    },
    "js_ts_app_v2.json": {
        "type_check_chain": ["formatValue"],
        "ctor_builds_deps": ["UserService"],
        "near_dup_groups": [["src/utils/formatDate.js::formatDate", "src/utils/formatTime.js::formatTime"]],
        "orphans": ["src/utils/unused.js"],
        "entry_points": ["src/index.ts"],
    },
    "clean_app_v2.json": {
        "entry_points": ["clean/main.py"],
    },
}


def main():
    OUT.mkdir(exist_ok=True)
    for name, build in FIXTURES.items():
        data = [f.to_dict() for f in build()]
        (OUT / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"wrote parsed_files/{name}  ({len(data)} files)")
    (HERE / "expected_v2.json").write_text(json.dumps(EXPECTED, indent=2) + "\n", encoding="utf-8")
    print("wrote expected_v2.json")


if __name__ == "__main__":
    main()
