# 老师改进方案 第一阶段 Docker 开发与验收

依据用户提供的《改进内容与实施方案.docx》，先实施P0输入正确性与可重复性增量。原Word不修改，已公开的1.0.0-beta.2-full-v3镜像不覆盖。

## 本阶段实际交付

1. HapMap网页/CLI入口：支持.hmp.txt及gzip、双碱基和IUPAC；保留VCF入口。提供结构模板及前5行预览。
2. 使用同版本FASTA确定正链REF，固定ALT剂量；负链显式互补。未知链、非法编码、多等位/非二倍体、参考不符、重复ID/坐标整批拒绝，不默默改成纯合。
3. 保存原始HapMap、原始标记字典、登记后训练对齐的标记字典、转换和上传审计。预测REF/ALT交换后，最终计数等位基因随训练方向记录，不沿用不一致的原始字典。
4. 网页启动分析前按内容计算指纹，包含输入、参考、先验、参数、种子/划分、源码、线程与环境记录。任务名称和展示前N条不进入指纹。哈希缓存使用文件身份/大小/mtime/ctime，读取中发生变化则拒绝。
5. 工作区级原子提交锁，运行中重复任务阻止启动；完成但缺结果不判为可复用。已有完整结果提示复用；明确重算要求新运行和原因，保留原结果。
6. 仅开放FASTA/GFF3/GO/KEGG齐全的参考版本。没有映射资源不宣称跨版本转换。空数据页不再指向作者旧服务器目录，首次默认选择训练批次。
7. 统一性状字典config/traits.json，提供中英文名、密度、单位、测定方法、优化方向和目标区间。单位/区间未知则标为未登记，不猜测。用户可在网页登记单位等口径，保存到当前工作区HOME的trait_dictionary.json，随新运行保存，用于设置、结果对照、报告与证据回答，旧运行不被更改。
8. 保留本地原有的共同SNP与位点顺序修订，并纳入精确交集、排序、重复位点、失败不发布结果的回归。哈希清单只更新受影响文件及新增模块，现为69项。

限制：指纹针对本阶段起由网页提交的任务；旧任务没有历史内容指纹，不能事后证明完全相同。CLI仍受原运行锁保护，完整的跨CLI/网页提交调度统一尚待后续补齐。
输入/设置改变时当前采用保守失效策略，并要求新建运行保留旧结果；按所有字段精确计算最小下游失效范围仍需继续细化。
现有图内可保留原始性状字段，结果页和报告提供对应字典，不宣称已重新生成所有旧图的轴标签。

## 建立独立开发目录

把maizegs-p0-development-kit.zip上传服务器/tmp后执行：

```bash
mkdir -p /hdd3/wrz/maizegs-development
unzip -n /tmp/maizegs-p0-development-kit.zip -d /hdd3/wrz/maizegs-development
cd /hdd3/wrz/maizegs-development
python3 bootstrap.py
```

bootstrap从已经存在的完整镜像导出对应业务源码，不启动容器，不复制模型/论文实体；然后核对旧文件哈希，应用开发增量。若源码不同会停止，不覆盖用户修改。
原镜像中的模型/论文链接在宿主机可能不可解析，但在开发容器中可指向镜像内/opt/bundle。
更新包只包含源码/配置/测试，不包含数据、密钥或原知识库。此阶段没有新的软件依赖，不需要重新构建原6.4GB镜像。

目录：source是可编辑源码，dev-data是独立测试输入和结果，dev-home是独立会话与索引，不共用原发布目录的可写数据。
所有开发Compose命令在/hdd3/wrz/maizegs-development执行。勿复制开发目录的.env到别的用户账号。

## 容器测试

```bash
docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app python scripts/verify_frozen.py
docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app python -m unittest discover -s tests -v
docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app Rscript tests/test_gwas_circular.R
docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app Rscript tests/test_phenotype_density.R
```

测试配置临时遮盖真实文献索引，并在测试进程入口清除GS_CONVERSATION_DIR/GS_TRAIT_DICTIONARY，使各用例传入的临时工作区生效，不写入开发工作区的真实会话目录。
早期开发包未清除会话环境变量，会使会话/计划检查点测试找不到预期临时文件。旧包可在run命令的app后加env -u GS_CONVERSATION_DIR -u GS_TRAIT_DICTIONARY，再接python测试命令，无需重建镜像。
当前本机Docker服务未运行，未在本机声称容器测试已通过；本地已验证78项可执行Python回归。完整本地回归中LangGraph和sklearn相关用例因本地运行时未安装对应依赖而不能执行，必须在已含这些依赖的服务器镜像中验收。HapMap登记测试在本机替代samtools索引适配器，服务器安装了samtools时自动调用真实工具；真实工具链和真实HapMap仍需验收。

## 启动开发网页

容器测试通过后：

```bash
docker compose up -d --no-build --pull never
docker compose logs --tail=100 app
```

电脑终端：

```bash
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18508:127.0.0.1:18507 wangy@10.129.19.254
```

打开http://127.0.0.1:18508。开发端口18507与既有发布端口分离，Compose项目名也不同。
首次启动从镜像初始化独立索引。API仍网页填写。先登记一批小规模真实HapMap训练数据再验收；VCF旧入口也需验证兼容。

## 验收清单

- AA/AT/TT与A/W/T保持同一剂量和杂合率，负链互补和参考坐标核对符合预期。
- 非法编码、重复样本/标记、未支持版本不产生已登记的半成品批次。
- 核对genotype/offspring_common/<批次>/marker_dictionary.tsv及source_marker_dictionary.tsv；预测对齐后计数方向与训练一致。
- 同一任务两窗口提交不会启动两个进程；改名称或展示数量不重算；缺结果不当完成。
- 新建重算要求原因，生成独立目录，原任务结果不被覆盖；原目录中断任务可续跑。
- config/traits.json登记真实单位和方法，PH/EH目标区间由实际育种标准决定。不会因填写显示元数据自动改变模型或启用多性状权重。
- 新任务保存trait_dictionary.json，结果与报告能够查看；证据回答不得凭YD简称猜测单位。
- 源码修改后docker compose restart app加载；有分析运行时先停止任务再重启。

## 后续阶段及数据依赖

P1继续做文献更新管理、亲本描述统计/报告、同环境SD609对照、快速GBLUP基线。
SD609身份、单位、重复/区组和对照记录需要真实试验数据，不能替用户补造。GBLUP需先对比现有G实现和固定验证划分。
P2的跨版本坐标转换需要可靠映射及已知位点验证，多性状联合模型需要数据与独立验证。这些不在本阶段冒称完成。
开发验收通过后生成新基线与发布镜像，不直接修改已公开标签。
