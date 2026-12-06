from __future__ import annotations
import json, shutil, tempfile
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from affinity_lab.audit import audit
from affinity_lab.analyze import analyze, build_family_map, load_classification
from affinity_lab.ingest import load_observations

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
SELECTED_COUNT = 47

def build_investor_graph(paths, root):
    observations = load_observations(paths, allowed_id_schemes={"share_id"})
    classification = load_classification(root)
    family_map, family_members = build_family_map(
        {o.instrument_id for o in observations}, classification
    )
    grouped = defaultdict(set)
    for row in observations:
        if row.id_scheme == "share_id":
            grouped[(family_map.get(row.instrument_id, row.instrument_id), row.observed_on.isoformat())].add(row.investor_id)
    evidence = {}
    for (instrument, day), ids in grouped.items():
        for left, right in combinations(sorted(ids), 2):
            item = evidence.setdefault((left, right), {"instruments": set(), "dates": set()})
            item["instruments"].add(instrument)
            item["dates"].add(day)
    ranked = sorted(evidence.items(), key=lambda x: (len(x[1]["instruments"]), len(x[1]["dates"]), x[0]), reverse=True)
    degree = defaultdict(int)
    for (left, right), item in ranked:
        degree[left] += 1
        degree[right] += 1
    chosen = {x for x, _ in sorted(degree.items(), key=lambda x: (-x[1], x[0]))[:120]}
    edges = [{
        "from": left, "to": right,
        "shared_instruments": len(item["instruments"]),
        "shared_dates": len(item["dates"]),
        "instrument_examples": sorted(item["instruments"])[:8],
        "date_examples": sorted(item["dates"])[:8],
    } for (left, right), item in ranked if left in chosen and right in chosen][:300]
    nodes = [{
        "id": investor, "label": "سهام‌دار " + investor[-6:],
        "value": degree[investor],
        "title": "share_id: " + investor + " | ارتباط‌ها: " + str(degree[investor])
    } for investor in sorted(chosen)]
    return {
        "identity_scheme": "share_id", "observation_count": len(observations),
        "investor_count": len({o.investor_id for o in observations}),
        "instrument_count": len({o.instrument_id for o in observations}),
        "instrument_family_count": len(family_members),
        "instrument_date_groups": len(grouped), "candidate_pair_count": len(evidence),
        "displayed_node_count": len(nodes), "displayed_edge_count": len(edges),
        "nodes": nodes, "edges": edges,
        "methodology": [
            "An edge means two verified share_id identities were both disclosed as positive holders of the same instrument on the same observation date.",
            "This is co-holding evidence only. It does not establish a purchase, sale, coordinated trading, common beneficial ownership, or causality.",
            "Only observed holdings_history rows with positive shares are eligible.",
            "Only share_id is used; unlinked ondate_share_id records and name-only matches are excluded.",
            "Instrument variants are collapsed into families using symbol roots, ISIN, or exact full instrument titles before shared-holding edges are counted.",
            "The visualization is capped at the 120 highest-degree investors and 300 strongest shared-holding edges; full candidate counts are retained."
        ]
    }

def write_html(report, graph, network, target):
    payload = json.dumps({"report": report, "investor_graph": graph, "instrument_network": network},
                         ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    page = r"""<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>گزارش شبکه سرمایه‌گذاران - ۴۷ فایل | Tloomberg</title>
<script src="https://unpkg.com/vis-network/standalone/umd/vis-network.min.js"></script>
<style>
:root{color-scheme:dark;--bg:#0b1020;--panel:#141d30;--line:#293750;--muted:#9eabc1;--txt:#edf2fb;--accent:#70a5ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);font:14px Tahoma,Arial,sans-serif}main{max-width:1450px;margin:auto;padding:22px}
.hero,.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px}h1{font-size:23px;margin:0 0 10px}.muted{color:var(--muted);line-height:1.9}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px;margin:14px 0}.metric strong{display:block;font-size:25px;margin-top:8px;color:var(--accent)}
.tabs{display:flex;gap:8px;margin:14px 0;flex-wrap:wrap}button{border:1px solid var(--line);background:#1b2942;color:var(--txt);padding:10px 15px;border-radius:9px;cursor:pointer}button.active{background:#31568f}
.panel{display:none}.panel.active{display:block}#graph{height:640px;background:#0d1526;border:1px solid var(--line);border-radius:12px}
.note{border-right:4px solid #e0a84c;padding:12px 14px;background:#292316;border-radius:8px;line-height:1.9;margin:14px 0}
table{width:100%;border-collapse:collapse;margin-top:12px}td,th{padding:10px;border-bottom:1px solid var(--line);text-align:right}th{color:#b8c8e2}@media(max-width:700px){main{padding:12px}#graph{height:520px}}
</style></head><body><main>
<section class="hero"><h1>گزارش آزمایش شبکه سرمایه‌گذاران Tloomberg</h1>
<div class="muted">اجرای بازتولیدپذیر روی ۴۷ فایل تاریخچه سهام‌داران با کمترین حجم. فایل طبقه‌بندی نمادها فقط مرجع کمکی است و جزو ۴۷ فایل نیست.</div>
<div class="note"><b>محدودیت تفسیر:</b> اتصال دو سرمایه‌گذار فقط یعنی هر دو در یک نماد و در یک تاریخ گزارش‌شده، سهام‌دار مثبت بوده‌اند. این داده به‌تنهایی خریدوفروش یا هماهنگی معاملاتی را اثبات نمی‌کند.</div></section>
<div id="metrics" class="metrics"></div>
<div class="tabs"><button class="active" data-tab="investors">شبکه سرمایه‌گذار ↔ سرمایه‌گذار</button><button data-tab="stocks">شبکه نماد ↔ نماد</button></div>
<section id="investors" class="panel active card"><h2>گراف هم‌سهام‌داری سرمایه‌گذاران</h2><p class="muted">گره‌ها شناسه‌های share_id هستند. ضخامت یال بر اساس تعداد نمادهای مشترک است. برای دیدن شواهد روی یال کلیک کنید.</p><div id="graph"></div><div id="details" class="muted"></div></section>
<section id="stocks" class="panel card"><h2>شبکه ارتباط نمادها</h2><p class="muted">نمادهایی که سهام‌دار تأییدشده مشترک دارند. جزئیات کامل پنجره‌های زمانی در JSON خروجی است.</p><div id="stock-summary"></div></section>
<section class="card" style="margin-top:14px"><h2>روش‌شناسی</h2><ul id="method"></ul><div id="quality"></div></section>
</main><script>const DATA=__PAYLOAD__;const g=DATA.investor_graph,s=DATA.report,n=DATA.instrument_network;
const fmt=x=>new Intl.NumberFormat('fa-IR').format(x||0);
const metrics=[['فایل‌های تاریخچه',47],['مشاهدات معتبر share_id',g.observation_count],['سرمایه‌گذاران یکتا',g.investor_count],['خانواده نمادها',g.instrument_family_count],['جفت‌های کاندید سرمایه‌گذار',g.candidate_pair_count],['یال‌های نمایشی',g.displayed_edge_count]];
document.getElementById('metrics').innerHTML=metrics.map(x=>'<div class="hero metric"><span class="muted">'+x[0]+'</span><strong>'+fmt(x[1])+'</strong></div>').join('');
document.querySelectorAll('button[data-tab]').forEach(b=>b.onclick=()=>{document.querySelectorAll('button[data-tab]').forEach(x=>x.classList.toggle('active',x===b));document.querySelectorAll('.panel').forEach(x=>x.classList.toggle('active',x.id===b.dataset.tab));});
const nodes=new vis.DataSet(g.nodes);const edges=new vis.DataSet(g.edges.map((e,i)=>Object.assign({},e,{id:i,width:1+Math.min(8,e.shared_instruments*1.5),title:e.shared_instruments+' نماد مشترک / '+e.shared_dates+' تاریخ مشترک'})));
const graph=new vis.Network(document.getElementById('graph'),{nodes:nodes,edges:edges},{nodes:{shape:'dot',font:{color:'#edf2fb',size:14},scaling:{min:8,max:28}},edges:{color:{color:'#6689bd',highlight:'#ffc46b'},smooth:{type:'continuous'}},physics:{solver:'forceAtlas2Based',forceAtlas2Based:{gravitationalConstant:-45,springLength:120,springConstant:.04},stabilization:{iterations:180}},interaction:{hover:true,tooltipDelay:120}});
graph.on('click',p=>{if(!p.edges.length)return;const e=edges.get(p.edges[0]);document.getElementById('details').innerHTML='<h3>شواهد ارتباط انتخاب‌شده</h3><p>شناسه‌ها: '+e.from+' و '+e.to+'</p><p>نمادهای مشترک: '+e.instrument_examples.join('، ')+'</p><p>تاریخ‌های نمونه: '+e.date_examples.join('، ')+'</p><p>نماد مشترک: '+fmt(e.shared_instruments)+' | تاریخ مشترک: '+fmt(e.shared_dates)+'</p>';});
document.getElementById('stock-summary').innerHTML=(n.windows||[]).map(w=>'<h3>پنجره '+w.window_days+' روزه</h3><p>جفت نمادهای کاندید: '+fmt(w.verified_share_id_network.candidate_pair_count)+' | جفت بین خانواده‌های متفاوت: '+fmt(w.verified_share_id_network.cross_family_pair_count)+'</p><table><thead><tr><th>نماد A</th><th>نماد B</th><th>سهام‌داران مشترک مستقل</th><th>امتیاز نمایشی</th></tr></thead><tbody>'+w.verified_share_id_network.top_pairs.slice(0,12).map(e=>'<tr><td>'+e.instrument_a+'</td><td>'+e.instrument_b+'</td><td>'+fmt(e.independent_holder_count)+'</td><td>'+fmt(e.score_0_100)+'</td></tr>').join('')+'</tbody></table>').join('');
document.getElementById('method').innerHTML=g.methodology.map(x=>'<li>'+x+'</li>').join('');
document.getElementById('quality').innerHTML='<p>فایل‌های تاریخچه: '+fmt(s.selected_instrument_workbook_count)+
'. ردیف‌های خام holdings_history: '+fmt(s.audit.holdings_history_profile.rows)+
'. ردیف‌های observed: '+fmt(s.audit.holdings_history_profile.data_availability_status_counts.observed)+
'. ردیف‌های not disclosed: '+fmt(s.audit.holdings_history_profile.data_availability_status_counts.not_disclosed_on_date)+
'. شناسه‌های یکتای share_id: '+fmt(g.investor_count)+
'. خانواده‌های نماد: '+fmt(g.instrument_family_count)+
'. جفت نمادهای دارای شاهد share_id: '+fmt(s.analysis_summary.windows[0].candidate_pairs)+
'. کاندیدهای مبتنی بر نام حقوقی (تأییدنشده): '+fmt(s.analysis_summary.legal_name_candidate_pair_count)+
'.</p><p class="muted">در این نمونه هیچ جفت نماد متفاوتی با شاهد share_id تأییدشده به دست نیامد. ۲۹ جفت مبتنی بر نام حقوقی نیز همگی در طبقه شواهد ضعیف/وابسته قرار گرفتند و نباید رابطه قطعی تلقی شوند.</p>';
</script></body></html>"""
    target.write_text(page.replace("__PAYLOAD__", payload), encoding="utf-8")

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    candidates = sorted((p for p in ROOT.glob("*.xlsx") if not p.name.startswith("~$") and p.name != "instrument_classification.xlsx"),
                        key=lambda p: (p.stat().st_size, p.name))
    if len(candidates) < SELECTED_COUNT:
        raise SystemExit("Expected at least 47 instrument workbooks; found " + str(len(candidates)))
    selected = candidates[:SELECTED_COUNT]
    with tempfile.TemporaryDirectory(prefix="tsetmc-affinity-47-") as temp:
        subset = Path(temp)
        for source in selected:
            shutil.copy2(source, subset / source.name)
        classification = ROOT / "instrument_classification.xlsx"
        if classification.is_file():
            shutil.copy2(classification, subset / classification.name)
        audit_report = audit(subset)
        analysis_report = analyze(subset, windows=[0, 1, 3, 5], top_n=100)
        graph = build_investor_graph([subset / p.name for p in selected], subset)
        report = {
            "selected_instrument_workbook_count": len(selected),
            "selection_rule": "47 smallest .xlsx files by byte size, excluding instrument_classification.xlsx; ties broken by filename",
            "selected_files": [{"name": p.name, "bytes": p.stat().st_size} for p in selected],
            "classification_reference_included": classification.is_file(),
            "audit": audit_report,
            "analysis_summary": {
                "eligible_observation_count": analysis_report["eligible_observation_count"],
                "distinct_composite_identities": analysis_report["distinct_composite_identities"],
                "distinct_instrument_count": analysis_report["distinct_instrument_count"],
                "distinct_instrument_family_count": analysis_report["distinct_instrument_family_count"],
                "legal_name_candidate_pair_count": analysis_report["exact_legal_name_same_day_candidates"]["candidate_pair_count"],
                "legal_name_validation_tiers": analysis_report["legal_name_candidate_validation"]["validation_tier_counts"],
                "windows": [{"window_days": w["window_days"], "candidate_pairs": w["verified_share_id_network"]["candidate_pair_count"],
                             "cross_family_pairs": w["verified_share_id_network"]["cross_family_pair_count"]} for w in analysis_report["windows"]],
            },
        }
        (OUT / "dataset_audit_47.json").write_text(json.dumps(audit_report, ensure_ascii=False, indent=2), encoding="utf-8")
        (OUT / "network_analysis_47.json").write_text(json.dumps(analysis_report, ensure_ascii=False, indent=2), encoding="utf-8")
        (OUT / "investor_graph_47.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
        (OUT / "run_report_47.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        write_html(report, graph, analysis_report, OUT / "investor_network_47.html")
    print(json.dumps({"selected_workbooks":len(selected),"eligible_observations":graph["observation_count"],
        "investors":graph["investor_count"],"instruments":graph["instrument_count"],
        "investor_pairs":graph["candidate_pair_count"],"displayed_nodes":graph["displayed_node_count"],
        "displayed_edges":graph["displayed_edge_count"],"output":"output/investor_network_47.html"},ensure_ascii=False,indent=2))

if __name__ == "__main__":
    main()
