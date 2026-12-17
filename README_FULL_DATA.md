# 全量数据、内部知识与测试数据说明

本文件替代此前以 36 人子集为中心的数据口径。**测试工作区的 40 位患者不是全量数据集，也不参与全量统计。**

> **仓库分发边界：** Git 仅包含处理脚本，不包含 `dataset/` 下的原始或派生数据、质量清单、报告文本、标签和 mini 数据包。下文行数与质量结果是在获得授权的本机数据盘上生成的实测记录；新克隆需要自行准备合规源数据并运行 ETL，不能把文档中的统计当作仓库内附带了数据。

## 1. 全量处理结果（本机实际存在的数据）

| 数据系列 | 覆盖与处理量 |
|---|---:|
| MIMIC-IV v3.1 核心 | 官方 31 表中本地存在 8 表，全部行已处理 |
| 患者 patients | 364,627 |
| 住院 admissions | 546,028 |
| 诊断 diagnoses_icd | 6,364,488 |
| ICD 字典 | 112,107 |
| 检验 labevents | 158,374,764 |
| ICU 停留 icustays | 94,458 |
| 监护 chartevents | 432,997,491 |
| 出入量 outputevents | 5,359,395 |
| MIMIC-IV-ED v2.2 | 6 表齐全 |
| ED 停留 / 诊断 | 425,087 / 899,050 |
| ED 用药复核 medrecon | 2,987,342 |
| ED 自动药柜 pyxis | 1,586,053 |
| ED 分诊 triage / 生命体征 | 425,087 / 1,564,610 |
| **上述 14 表合计** | **612,100,587 行** |

原始 CSV 通过同盘硬链接纳入 `dataset/full/raw/`，不重复占用一份 58GB；类型化压缩 Parquet 位于 `dataset/full/parquet/`，约数 GB。DuckDB 查询直接使用 Parquet 谓词下推，单患者检验/诊断抽查为亚秒级。

### 官方缺失表

本地未找到其余 23 张 MIMIC-IV 核心表，包括 `prescriptions`、`procedures_icd`、`microbiologyevents`、`inputevents`、`d_labitems`、`d_items`、`transfers`、`emar`、`poe` 等。完整名单：`dataset/full/manifests/coverage.json`。

MIMIC-IV-Note、MIMIC-III 原始表、eICU 原始数据也未在本机核实到；已有论文、benchmark 代码和派生文件不等于这些原始数据集。需要相应 PhysioNet 授权下载后，才能称对应系列“全量”。

## 2. 完整清洗与质量口径

运行：

```bash
.venv/bin/python scripts/full_etl.py --resume
.venv/bin/python scripts/standardize_full.py
```

三层结构：

1. **原始/类型层**：保留所有源行和 `_source_row`，统计非空、类型转换失败、重复主键、源字节数和 SHA-256。
2. **clean 层**：保留所有行，增加 ICD 标题、时间/键有效性、数值状态、肌酐/BUN/血糖单位换算与归一化参考范围。
3. **usable 层**：只应用明确的分析规则——有效核心键和时间区间；监护/出入量去除所有源字段完全相同的重复行；异常检验值保留并标记，不做无依据删除。

质量结果：

- 数值和时间字段的 TRY_CAST 失败计数为 0；
- `labevent_id` 重复主键组为 0；
- 住院、ICU、诊断、检验的孤立 subject/hadm 关联为 0；
- 175 条住院记录出院时间早于入院，已在 clean 标记并从 usable 排除；
- 76 条 ED stay 的 subject 不在核心 patients 表，保留并标记；
- 3,591,313 条非正 `valuenum` 被标记而非全局删除，因为零值对部分项目可能有临床意义；
- `hadm_id` 为空的检验大量属于门诊记录，不按“孤立住院”错误处理。

详细报告：

- `dataset/full/qa/full_etl_report.json`
- `dataset/full/qa/referential_and_time_checks.json`
- `dataset/full/qa/standardization_report.json`
- 每表 `dataset/full/qa/<module>.<table>.json`

## 3. 内部知识构建

```bash
.venv/bin/python scripts/build_knowledge.py
```

已生成：

- **227,835** 份 CXR 报告全文，关联 subject/study 与源路径；
- **377,110** 条 CXR 元数据，**227,827** 条 CheXpert/NegBio 标签与 split；
- **800,035** 条 ECG 机器测量和记录索引，**609,272** 条波形—笔记链接；
- ICD 字典及项目已有的 itemid–LOINC、inputevents–RxNorm、outputevents–LOINC 等映射；
- 统一概念注册表与 Parquet 检索视图。

CXR JPG 和 ECG 波形本体仍在原数据盘，当前纳入元数据、报告、测量和路径索引，不声称已复制全部影像/波形。

## 4. 测试数据搭建

已有 MIMIC-IV extracted benchmark 被作为**独立测试资产**：

- 77,547 个 ICU stays；
- 1,335,285 条诊断；
- 死亡任务 train/test/val：29,171 / 5,302 / 2,161；
- 表型任务 train/test/val：60,909 / 11,845 / 4,756；
- 114,144 个实际 episode 文件索引；
- `dataset/full/test_bundle/benchmark_labels_long.parquet`：1,974,384 条长表标签记录。

未重新划分、过采样或生成标签。1,853,323 条标签有对应 episode；121,061 条缺少 episode 文件（主要是源目录未提供的 val 时序），已在 `episode_available` 中逐条标记。数据加载器必须先过滤 `episode_available=true`，并按 subject/group 防止患者级泄漏。

## 5. 应用入口

使用 `researcher / research123` 登录，用途自动切到 `research`：

- **全量数据**：真实全表行数、质量结果、缺失表、全量患者与事件查询；
- **知识与测试**：ICD/CXR/ECG 检索、benchmark 划分与 episode 可用性；
- **测试工作区**：原 SQLite 中的 36 人测试夹具 + 4 个明确标记的合成病例，仅用于演示审核、NLQ、队列和导出闭环。

全量 API 位于 `/api/v1/full/*`，要求 `full_data:read` 与研究/质控用途，并记录审计。全量查询直接读 Parquet，不会在失败时回退到合成数据。

## 6. 补齐其余数据集

将完整官方 CSV 放入对应源目录，并通过 `MIMIC_IV_DIR`、`MIMIC_ED_DIR` 等环境变量指定实际路径（完整清单见 `.env.example`；ETL 脚本读取进程环境变量，不会自动加载 `.env`）。也可以将数据放在 `dataset/source/` 的默认位置。官方核心表 DDL 已随源码提供于 `deploy/mimic_iv_create.sql`，其上游 MIT 许可证见 `deploy/MIMIC_CODE_LICENSE.txt`。

```bash
export MIMIC_IV_DIR=/path/to/mimic-iv-3.1
export MIMIC_ED_DIR=/path/to/mimic-iv-ed-2.2/ed
.venv/bin/python scripts/check_sources.py
.venv/bin/python scripts/full_etl.py --resume
.venv/bin/python scripts/standardize_full.py
```

MIMIC 数据仅限遵守 PhysioNet 数据使用协议和机构授权的本地研究，不得公开传播原始数据、Parquet、数据库或可反推患者的导出。

## 7. MiniDataset 内容与分发状态

本地 `dataset/minidataset/` 从每个实际使用的结构化表按源文件或 Parquet 扫描顺序取前 100 行，不足 100 行的保留全表。共 **70 个表、6,806 行**，每表同时提供 CSV 和 Parquet；另有前 100 份 CXR 报告全文、前 100 个 episode 对应的 100 个时序 CSV、字段字典、术语映射、来源清单和校验值。ZIP 约 776 KiB，其 SHA-256 为：

```text
9670b697c9cb6261d533742c6dc3bc3a567861da6f2945d93e933425f3ae941c
```

| 分组 | 表数 | 内容 |
|---|---:|---|
| `hosp` | 5 | `patients`、`admissions`、`diagnoses_icd`、`d_icd_diagnoses`、`labevents` |
| `icu` | 3 | `icustays`、`chartevents`、`outputevents` |
| `ed` | 6 | `edstays`、`diagnosis`、`medrecon`、`pyxis`、`triage`、`vitalsign` |
| `standard` | 16 | 住院、ICU、检验、监护、出入量、诊断、ED stays/诊断和患者表的 `clean`/`usable` 派生结果 |
| `knowledge` | 19 | CXR 元数据、CheXpert/NegBio 标签、报告与 split；ECG 测量、记录和波形—笔记链接；概念注册表；LOINC/RxNorm 等映射 |
| `test` | 12 | benchmark stays/diagnoses、死亡与表型 listfile、表型标签、episode 索引及统一长表标签 |
| `mart` | 1 | `mart_patient_summary` 患者级汇总 |
| `legacy_subset` | 8 | 早期 36 人 MIMIC 测试子集的住院、诊断、检验、ICU、监护和出入量样本；其中 `patients` 为 36 行 |

“前 100 条”**不保证跨表属于同一患者**，因此只适合 schema、加载器、ETL 和接口测试，不是统计代表性队列，也不能直接用于关联患者分析。需要关联闭环时，应在授权环境中使用完整全量层，或按同一组 `subject_id/hadm_id/stay_id` 另行生成关联队列。

**当前 GitHub 仓库是公开仓库，因此实际上传范围仅包括本节说明和已有的可复现构建脚本，不包括上述 CSV、Parquet、报告文本、episode 时序、ZIP、患者级索引或带源路径/哈希的完整清单。** 即使只取 100 行或移除直接姓名，这些记录仍可能包含受限的去标识标识、临床时间、用药、检验、报告和 benchmark episode 信息；改为“私有仓库”本身也不自动满足 PhysioNet 再分发要求。完整 mini 包继续仅保留在本地授权环境，数据使用与共享须遵守 PhysioNet 数据使用协议及机构要求。
