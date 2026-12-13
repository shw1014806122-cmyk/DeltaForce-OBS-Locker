from __future__ import annotations

from app.database import Database, new_id, utc_now

PUBLIC_PROJECTS = [
    {
        "code": "GKSL-2022-001",
        "name": "沾38-斜100井场石油开采（钻井）项目",
        "client": "胜利油田鲁胜石油开发有限责任公司",
        "location": "东营市河口区义和镇滨孤路以南、荣乌连接线以西梁家村内",
        "region": "东营市河口区",
        "longitude": 118 + 22 / 60 + 19 / 3600,
        "latitude": 37 + 52 / 60 + 37 / 3600,
        "project_type": "多种工程组合项目",
        "nature": "改扩建",
        "scale": "新钻油井1口；DN76输油管线30米",
        "content": "在老井场内新建沾38-斜100油井1口，新铺DN76无缝钢管输油管线30米。",
        "status": "资料收集中",
        "deliverable_type": "水土保持方案报告表（公示成果）",
        "notes": "仅录入公开公示明确披露的信息；土石方、永久/临时占地拆分、工期和监测数据均未公开，须以合法取得的原始资料补充。",
        "land_area": 1.40,
        "is_sample": 1,
        "source_url": "http://dysfpj.com/anping/showzyyj/805.html",
        "unit_name": "老井场及输油管线（公示整体口径）",
    },
    {
        "code": "GKSL-2022-002",
        "name": "桩西油田桩古12块沙四上产能建设工程",
        "client": "胜利油田鲁胜石油开发有限责任公司",
        "location": "东营港经济开发区，海港路以南、海洋路以北、港西三路以东、港西二路以西",
        "region": "东营港经济开发区",
        "longitude": 118 + 51 / 60 + 58 / 3600,
        "latitude": 38 + 4 / 60 + 30 / 3600,
        "project_type": "多种工程组合项目",
        "nature": "改扩建",
        "scale": "新钻油井4口；DN76输油管线160米",
        "content": "依托桩110-斜1老井场新建4口油井，共用1个井台；铺设DN76无缝钢管输油管线共160米至新建井场阀组。",
        "status": "资料收集中",
        "deliverable_type": "水土保持方案报告表（公示成果）",
        "notes": "仅录入公开公示明确披露的信息；土石方、永久/临时占地拆分、工期和监测数据均未公开，须以合法取得的原始资料补充。",
        "land_area": 1.36,
        "is_sample": 1,
        "source_url": "http://dysfpj.com/anping/showzyyj/806.html",
        "unit_name": "共用井台及输油管线（公示整体口径）",
    },
]

KNOWLEDGE = [
    {
        "category": "国家法规",
        "title": "生产建设项目水土保持方案管理办法",
        "number": "水利部令第53号",
        "issuer": "中华人民共和国水利部",
        "publish_date": "2023-01-17",
        "effective_date": "2023-03-01",
        "region": "全国",
        "source_url": "https://www.gov.cn/gongbao/content/2023/content_5750628.htm",
        "content": "第七条：征占地面积5公顷以上或者挖填土石方总量5万立方米以上，应编制报告书；征占地面积0.5公顷以上、不足5公顷或者挖填土石方总量1000立方米以上、不足5万立方米，应编制报告表；两项分别不足0.5公顷和1000立方米的，不需要编制方案，但仍应做好水土流失防治。实际适用须结合第五条及主管部门要求人工确认。",
    },
    {
        "category": "工作指南",
        "title": "生产建设项目水土保持工作指南（2026年版）",
        "number": "水利部水土保持监测中心公开资料",
        "issuer": "水利部水土保持监测中心",
        "publish_date": "2026-09-01",
        "effective_date": "2026-09-01",
        "region": "全国",
        "source_url": "http://swcc.mwr.gov.cn/gonggao/202609/t20260901_2141094.htm",
        "content": "用于辅助核对报告书、报告表及无需编报方案的规模口径。软件中的成果类型仅作预判，须结合项目所处区域、主管部门要求及有效法规进行人工确认。",
    },
    {
        "category": "技术标准",
        "title": "生产建设项目水土保持技术标准",
        "number": "GB 50433-2018",
        "issuer": "住房和城乡建设部",
        "publish_date": "2018-11-01",
        "effective_date": "2019-04-01",
        "region": "全国",
        "source_url": "https://www.mohurd.gov.cn/gongkai/zc/wjk/art/2024/art_17339_777783.html",
        "content": "现行国家标准。用于生产建设项目水土保持方案及后续设计的技术工作；引用具体条文时应核对合法取得的标准正文，不以软件摘要替代标准原文。",
    },
    {
        "category": "技术标准",
        "title": "生产建设项目水土流失防治标准",
        "number": "GB/T 50434-2018",
        "issuer": "住房和城乡建设部",
        "publish_date": "2018-11-01",
        "effective_date": "2019-04-01",
        "region": "全国",
        "source_url": "http://zxzj.mwr.gov.cn/gzzx/kgdf/stbc/index_153.html",
        "content": "与GB 50433-2018同日批准发布，自2019年4月1日起实施。防治指标目标值及适用条件必须按项目实际与标准正文确认。",
    },
    {
        "category": "东营规定",
        "title": "关于加强油气资源探采合一开发涉及的钻井及配套设施临时用地管理的意见",
        "number": "东自然资规字〔2024〕58号",
        "issuer": "东营市自然资源和规划局、油地融合发展部",
        "publish_date": "2024-07-10",
        "effective_date": "2024-05-31",
        "region": "东营市",
        "source_url": "http://www.dongying.gov.cn/art/2024/7/10/art_245895_21166.html",
        "content": "施工便道、运输便道宽度不超过8米；钻井井深1000米及以下井场不超过3900平方米，1000—3000米不超过9000平方米，3000—5000米不超过10000平方米，5000米以上不超过12000平方米；同一井场每增加一口井，增加面积不超过单井井场基础的20%。同时要求尽量不占或少占耕地、依法复垦并留存施工及影像记录。具体项目须核对文件时效和适用情形。",
    },
    {
        "category": "区域自然条件",
        "title": "东营市地貌与气候（东营年鉴2025卷）",
        "issuer": "东营市人民政府",
        "publish_date": "2026-03-03",
        "effective_date": "",
        "region": "东营市",
        "source_url": "http://www.dongying.gov.cn/col/col307764/index.html",
        "content": "地势沿黄河走向自西南向东北倾斜，微地貌包括古河滩高地、河滩高地、微斜平地、浅平洼地和海滩地。属暖温带大陆性季风气候，冬寒夏热、四季分明；春季干旱多风，夏季炎热多雨。区域描述仅用于背景检索，具体工程仍须项目资料与现场调查支撑。",
    },
    {
        "category": "区域自然条件",
        "title": "东营市水资源（东营年鉴2025卷）",
        "issuer": "东营市人民政府",
        "publish_date": "2026-03-04",
        "effective_date": "",
        "region": "东营市",
        "source_url": "http://www.dongying.gov.cn/col/col307765/index.html",
        "content": "全市常年年均降水量547毫米，多集中在夏季；小清河以北地下水基本为咸水或微咸水。全市70%以上用水来自黄河。该数据是区域背景，不可直接替代具体项目设计暴雨、侵蚀模数或预测参数。",
    },
    {
        "category": "区域规划",
        "title": "东营市水土保持规划（2016—2030年）批复",
        "number": "东政字〔2018〕12号",
        "issuer": "东营市人民政府",
        "publish_date": "2019-06-26",
        "effective_date": "2018-04-08",
        "region": "东营市",
        "source_url": "http://www.dongying.gov.cn/art/2019/6/26/art_186733_991.html",
        "content": "规划强调预防为主、保护优先，加强旱坡地、低标准台田和“四荒地”治理，完善小流域坡面径流调控体系和河道拦蓄工程体系，并强化水土保持监督管理与监测。项目是否位于规划确定的易发生水土流失区域须查询规划完整成果并人工核实。",
    },
]


def seed_public_data(db: Database) -> None:
    if db.setting("public_seed_version") == "1":
        return
    now = utc_now()
    for item in PUBLIC_PROJECTS:
        data = {key: value for key, value in item.items() if key != "unit_name"}
        project_id = new_id()
        db.insert(
            "projects",
            {**data, "id": project_id, "created_at": now, "updated_at": now},
        )
        db.insert("businesses", {"project_id": project_id, "notes": "公开示例不录入经营数据。"})
        db.insert(
            "engineering_units",
            {
                "project_id": project_id,
                "name": item["unit_name"],
                "unit_type": "组合工程",
                "total_area": item["land_area"],
                "source_note": item["source_url"],
                "confirmed": 0,
                "created_at": now,
            },
        )
        db.insert(
            "tasks",
            {
                "project_id": project_id,
                "title": "补充并确认公开公示未披露的项目资料",
                "detail": "重点补充土石方总量、永久/临时占地、工期、原始设计与现场资料；公开示例不能直接作为正式成果。",
                "priority": "高",
                "created_at": now,
            },
        )
    for entry in KNOWLEDGE:
        db.insert("knowledge_entries", {**entry, "verified_at": now})
    db.set_setting("public_seed_version", "1")
    db.log("初始化公开资料", "载入2个东营公开项目示例及8条法规、区域资料")
