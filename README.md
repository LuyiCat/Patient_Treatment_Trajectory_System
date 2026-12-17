# 迹析 MedTrace · 患者诊疗轨迹分析平台

基于 **Vue 3 + TypeScript + Vite + Pinia + ECharts** 与 **FastAPI + SQLAlchemy** 的完整可运行系统，覆盖患者检索、统一诊疗时间轴、检验趋势、治疗甘特、诊断—事件—证据关系图、队列纳排、受控 NLQ、证据复核、CSV 导出与审计。

## 1. 立即启动（无需 Docker / 外部数据库）

要求：Python 3.11+（已在本机 3.14 验证）、Node.js 20.19+ 或 22.12+（已在 Node 24 验证）。

```bash
./start.sh
```

打开 <http://127.0.0.1:5173>，API 文档在 <http://127.0.0.1:8000/api/docs>。

| 角色 | 用户名 | 密码 | 用途 |
|---|---|---|---|
| 医生 | `clinician` | `clinician123` | 临床诊疗、质控复核、审核、导出 |
| 研究员 | `researcher` | `research123` | 研究、队列、问答、导出 |
| 管理员 | `admin` | `admin123` | 全部用途与审计 |

首次启动若存在 `dataset/mimic_subset/manifest.json`，会装载本地 MIMIC 子集并补入 4 个合成演示病例；否则以 `--synthetic-only` 初始化。**Git 仓库不附带任何 MIMIC 数据、派生 Parquet、mini 数据包或本地数据库，因此新克隆默认只初始化明确标记的合成演示病例。**

也可以分两个终端运行：

```bash
# 终端 1
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/python scripts/load_database.py --synthetic-only   # 有 MIMIC 子集时省略 --synthetic-only
cd backend && ../.venv/bin/uvicorn app.main:app --reload --port 8000

# 终端 2
cd frontend && npm install && npm run dev
```

## 2. 全量数据入口（先读）

**此前的 36 人子集只保留为测试夹具，不再代表数据交付规模。** 已完成本机全部可用 MIMIC-IV/ED 表的全量清洗：14 张表共 **612,100,587 行**，并构建 CXR/ECG/ICD 知识层和 benchmark 测试包。完整覆盖、质量规则、缺失的 23 张官方核心表及测试集可用性，请先阅读：

- [README_FULL_DATA.md](README_FULL_DATA.md)
- `dataset/full/manifests/coverage.json`
- `dataset/full/qa/standardization_report.json`

使用 `researcher / research123` 登录后，可进入“全量数据”和“知识与测试”页面。下文第 3 节保留测试工作区与子集抽取说明。

## 3. 测试工作区与子集数据

在获得授权的本机环境中，MIMIC-IV v3.1 源数据可放在任意本地目录，并通过 `--source` 或 `MIMIC_IV_DIR` 指定。由于 `labevents.csv` 约 17GB、`chartevents.csv` 约 39GB，抽取脚本不会整表复制，而是流式读取并生成固定患者子集；这些输出只保留在本地，不进入 Git。

当前 `dataset/mimic_subset/` 实测结果：

| 项目 | 数量 / 大小 |
|---|---:|
| MIMIC 患者 | 36 |
| 住院记录 | 1,707 |
| ICU 停留 | 773 |
| 诊断记录 | 27,332 |
| 子集总大小 | 约 257MB |
| 孤立 ICU/诊断住院关联 | 0 |

`manifest.json` 记录患者选择规则、每个文件的扫描/保留行数、字节数、SHA-256 和关联校验。最终数据库另有 4 个明确标记的合成病例，共 40 位患者、1,711 次住院、486,792 条统一事件、466,259 条证据。

`dataset/` 还包含全字段字典、项目已有 itemid–LOINC 映射和 `processed/quality_report.json` 装载报告。

**MIMIC-IV 为受限的去标识患者数据。** 仅可在遵守 PhysioNet 数据使用协议、机构伦理和访问要求的环境中使用；不得公开分发子集、数据库或导出文件。敏感 CSV、SQLite 数据库和导出文件均被 `.gitignore` 排除。

### 从其他 MIMIC 源重建

```bash
.venv/bin/python scripts/extract_mimic_subset.py \
  --source /path/to/mimic-iv-3.1 --output dataset/mimic_subset --patients 36
.venv/bin/python scripts/load_database.py --reset
```

抽取使用 `csv.DictReader` 逐行扫描，不把大表整表读入内存。装载器分批提交并释放 ORM 对象；仅转换已注册的检验、监护和尿量项目，避免把全部 chartevents 无差别写入。

### 数据边界与时间语义

本机源目录只有 `patients`、`admissions`、`diagnoses_icd`、`d_icd_diagnoses`、`labevents`、`icustays`、`chartevents`、`outputevents`：

- 诊断、检验、监护、出入量、住院和 ICU 来自真实 MIMIC 子集；
- **不存在的处方、操作和病程不会从 MIMIC 表中伪造**。这些视图由 `P-SYNTH-*` 合成病例补全，并在 `source_table`、证据定位和界面徽标中明确标记；
- MIMIC 时间是去标识后的本地墙上时间，API 不擅自添加时区；诊断使用住院关联时间，不代表起病或确诊；
- 年龄采用 MIMIC `anchor_age`；中文诊断关键词通过常见英文字表扩展（感染/脓毒症/肺炎、糖尿病、高血压、肾病等）；
- 肌酐 `mg/dL × 88.4 = μmol/L`，BUN `× 0.357 = mmol/L`，血糖 `× 0.0555 = mmol/L`，参考范围随归一化单位转换。

## 3. 完整基础设施（PostgreSQL + Neo4j + Redis + worker）

```bash
cp .env.example .env   # 修改所有默认密钥和数据库密码
docker compose up --build
```

打开 <http://127.0.0.1:8080>。Compose 启动 PostgreSQL 17、Neo4j 5.26、Redis 7、FastAPI、独立 worker 和 Nginx/Vue 静态站点。API 启动时自动建表、装载数据并写入账号。

```bash
# 可选：把统一事件投影到 Neo4j
.venv/bin/python scripts/build_graph.py
```

无外部服务时，图查询使用同一授权约束下的 PostgreSQL 投影，后台任务由 FastAPI BackgroundTasks 执行；配置 `REDIS_URL` 后时间轴启用带权限指纹的短 TTL 缓存，Redis 故障自动回退数据库。生产部署仍需接入机构 OIDC/JWKS、对象存储、TLS、密钥管理、备份、专用数据库角色/RLS 和审计归档；当前内置账号仅用于开发验收。

## 4. 已实现的业务能力

- **身份与用途**：PBKDF2 密码哈希、JWT、RBAC、用途校验、患者授权集合；不存在与越权统一返回 404。
- **患者轨迹**：时间窗/类型过滤、稳定排序、HMAC 签名游标分页、请求序号与 AbortController 防竞态；密集监护泳道限量绘制并显示聚合数。
- **检验与治疗**：多指标序列、归一值和参考线、异常标记、用药/操作区间、原始表格等价视图。
- **关系图与证据**：就诊—诊断—事件—证据关系、来源主键、定位信息、内容哈希、关联主张；无独立原文的事件返回结构化摘要并明确提示。
- **队列**：年龄、性别、诊断双语关键词、检验项目/异常、ICU 规则；逐步进入/排除/剩余人数守恒、分布、成员下钻、快照与规则哈希。
- **NLQ**：中文确定性意图识别、术语同义词、患者身份识别、时间窗、澄清卡、注册模板、图表/表格/证据。可选 OpenAI 兼容模型只产生候选意图，不能注入患者范围或直接执行 SQL。
- **审核**：支持/反驳证据、版本号乐观锁、通过/驳回/要求修改、审核理由和历史。
- **导出与审计**：患者时间轴和队列 CSV；创建及下载时再次校验权限；记录 request_id、主体、用途、资源、结果数和真实耗时。

## 5. 测试与实测

```bash
cd backend && ../.venv/bin/pytest -q
cd ../frontend && npm run build
```

后端 13 项测试全部通过，覆盖认证、用途、患者隔离、分页完整性与篡改、单位换算、证据、审核权限与版本冲突、队列人数守恒、NLQ、导出、审计以及全量数据契约。

真实浏览器已走通登录、总览、患者时间轴、证据抽屉、关系图、NLQ 趋势、队列筛选与下钻、审核 v1→v2、CSV 导出和审计。真实 MIMIC 数据接口实测（本机 SQLite）：总览约 182ms、患者列表约 207ms（优化前）、时间轴首页约 109ms、肌酐序列约 8ms、关系图约 9ms、真实 NLQ 约 0.1s。以上为开发环境单次观测，不是并发性能承诺。

## 6. 目录

```text
backend/app/            FastAPI 路由、模型、授权、缓存、序列化、NLQ/队列服务
backend/tests/          集成与安全测试
frontend/src/           Vue 页面、组件、Pinia、路由、API 与图表
scripts/                数据抽取、装载、图 ETL、独立 worker
dataset/                本地数据子集、字段字典与质量报告（敏感 CSV 不入库）
deploy/                 Dockerfile、Nginx、PostgreSQL 初始化
docker-compose.yml      完整基础设施编排
```

本项目用于研究、教学与系统演示，不构成诊断或治疗建议。
