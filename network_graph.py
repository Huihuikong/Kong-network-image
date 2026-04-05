#!/usr/bin/env python3
"""从突变组合统计表生成可交互网络关系图（支持前端上传 Excel 替换数据）。"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import math
import random
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class MutationRecord:
    mutation_type: str
    count: int
    ratio: str

    @property
    def mutations(self) -> list[str]:
        return [m.strip() for m in self.mutation_type.split("/") if m.strip()]


def parse_count(raw: str) -> int:
    cleaned = str(raw).replace(",", "").strip()
    if not cleaned:
        raise ValueError("数量字段为空")
    return int(float(cleaned))


def load_records(input_path: Path) -> list[MutationRecord]:
    text = input_path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError("输入文件为空")

    first_line = text.splitlines()[0]
    delimiter = "\t" if "\t" in first_line else "," if "," in first_line else None

    records: list[MutationRecord] = []
    if delimiter:
        reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
        for row in reader:
            mutation_type = (row.get("突变类型") or row.get("mutation_type") or "").strip()
            count_raw = (row.get("数量") or row.get("count") or "").strip()
            ratio = (row.get("比例") or row.get("ratio") or "").strip()
            if mutation_type and count_raw:
                records.append(MutationRecord(mutation_type, parse_count(count_raw), ratio))
    else:
        lines = text.splitlines()
        for line in lines[1:]:
            if not line.strip():
                continue
            parts = re.split(r"\s+", line.strip())
            if len(parts) < 3:
                continue
            mutation_type, count_raw, ratio = parts[0], parts[1], parts[2]
            records.append(MutationRecord(mutation_type, parse_count(count_raw), ratio))

    if not records:
        raise ValueError("未能解析到有效数据，请检查输入格式。")
    return records


def log_scaled_size(value: float, min_size: float = 10, max_size: float = 70) -> float:
    if value <= 0:
        return min_size
    scaled = min_size + math.log10(value + 1) * 12
    return max(min(scaled, max_size), min_size)


def build_cooccurrence_graph(records: list[MutationRecord]) -> dict:
    node_counts: dict[str, int] = {}
    edge_counts: dict[tuple[str, str], int] = {}

    for rec in records:
        muts = rec.mutations
        for m in muts:
            node_counts[m] = node_counts.get(m, 0) + rec.count
        for a, b in itertools.combinations(sorted(set(muts)), 2):
            edge_counts[(a, b)] = edge_counts.get((a, b), 0) + rec.count

    if not node_counts:
        raise ValueError("未能从数据中提取突变位点")

    max_count = max(node_counts.values())
    nodes = []
    for m, c in sorted(node_counts.items(), key=lambda x: x[1], reverse=True):
        ratio = c / max_count if max_count else 0
        r = int(56 + ratio * 180)
        g = int(130 - ratio * 60)
        b = int(230 - ratio * 180)
        color = f"rgb({r},{g},{b})"
        nodes.append({"id": m, "label": m, "count": c, "size": log_scaled_size(c, 9, 68), "color": color, "hover": f"位点: {m}<br>累计数量: {c}", "font_color": "#1f2937"})

    edges = []
    for (a, b), c in sorted(edge_counts.items(), key=lambda x: x[1], reverse=True):
        edges.append({"source": a, "target": b, "count": c, "width": max(0.8, math.log10(c + 1) * 1.4), "color": "rgba(204,102,51,0.42)"})

    return {"nodes": nodes, "edges": edges}


def force_layout(nodes: list[dict], edges: list[dict], iterations: int = 350) -> dict[str, tuple[float, float]]:
    random.seed(42)
    ids = [n["id"] for n in nodes]
    n = len(ids)
    k = math.sqrt(1.0 / max(n, 1))

    pos = {node_id: [random.uniform(-0.5, 0.5), random.uniform(-0.5, 0.5)] for node_id in ids}
    disp = {node_id: [0.0, 0.0] for node_id in ids}
    max_edge = max((e["count"] for e in edges), default=1)
    t = 0.2
    cooling = t / max(iterations, 1)

    for _ in range(iterations):
        for node_id in ids:
            disp[node_id] = [0.0, 0.0]

        for i, v in enumerate(ids):
            for u in ids[i + 1 :]:
                dx, dy = pos[v][0] - pos[u][0], pos[v][1] - pos[u][1]
                dist = math.sqrt(dx * dx + dy * dy) + 1e-6
                rep = (k * k) / dist
                rx, ry = dx / dist * rep, dy / dist * rep
                disp[v][0] += rx
                disp[v][1] += ry
                disp[u][0] -= rx
                disp[u][1] -= ry

        for e in edges:
            v, u = e["source"], e["target"]
            dx, dy = pos[v][0] - pos[u][0], pos[v][1] - pos[u][1]
            dist = math.sqrt(dx * dx + dy * dy) + 1e-6
            weight = 0.7 + (e["count"] / max_edge) * 1.8
            attr = (dist * dist / k) * weight
            ax, ay = dx / dist * attr, dy / dist * attr
            disp[v][0] -= ax
            disp[v][1] -= ay
            disp[u][0] += ax
            disp[u][1] += ay

        for v in ids:
            dx, dy = disp[v]
            disp_len = math.sqrt(dx * dx + dy * dy) + 1e-6
            pos[v][0] += (dx / disp_len) * min(abs(dx), t)
            pos[v][1] += (dy / disp_len) * min(abs(dy), t)
            pos[v][0] = min(1.0, max(-1.0, pos[v][0]))
            pos[v][1] = min(1.0, max(-1.0, pos[v][1]))

        t -= cooling

    return {k_id: (v[0], v[1]) for k_id, v in pos.items()}


def write_plotly_html(graph: dict, output_path: Path) -> None:
    default_payload = {"nodes": graph["nodes"], "edges": graph["edges"], "positions": force_layout(graph["nodes"], graph["edges"])}
    payload_json = json.dumps(default_payload, ensure_ascii=False)

    html = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>病毒突变位点共现网络图</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/xlsx@0.18.5/dist/xlsx.full.min.js"></script>
</head>
<body style="margin:0;font-family:Arial,Helvetica,sans-serif;background:#fff;">
  <div style="padding:10px 14px;border-bottom:1px solid #e5e7eb;display:flex;gap:12px;align-items:center;flex-wrap:wrap;">
    <strong>病毒突变位点共现网络图</strong>
    <label><span style="font-size:13px;color:#374151;">上传Excel/CSV替换数据：</span><input id="fileInput" type="file" accept=".xlsx,.xls,.csv,.tsv,text/csv,text/tab-separated-values" /></label>
    <button id="resetBtn" style="padding:4px 10px;cursor:pointer;">恢复默认数据</button>
    <label style="font-size:13px;">节点缩放：
      <select id="sizeScaleMode">
        <option value="log10" selected>log10</option>
        <option value="log2">log2</option>
        <option value="linear">linear</option>
      </select>
    </label>
    <label style="font-size:13px;">网络展示：
      <select id="layoutMode">
        <option value="force" selected>力导布局</option>
        <option value="circular">环形布局</option>
        <option value="radial">径向分层</option>
      </select>
    </label>
    <label style="font-size:13px;">展示方法：
      <select id="viewMode">
        <option value="cooccurrence" selected>共发生网络图</option>
        <option value="venn">网络韦恩图</option>
        <option value="correlation">相关性网络图</option>
        <option value="circle">圈圈网络图</option>
        <option value="network">扩展网络图</option>
        <option value="hive">蜂巢图</option>
        <option value="chord">和弦图</option>
        <option value="arc">弧形图</option>
        <option value="heatmap">矩阵热图</option>
      </select>
    </label>
    <label style="font-size:13px;">
      <input id="countColorMode" type="checkbox" checked /> 按突变数量深浅着色
    </label>
    <label style="font-size:13px;">线条颜色 <input id="edgeColor" type="color" value="#cc6633" /></label>
    <label style="font-size:13px;">线条粗细 <input id="edgeWidth" type="range" min="1" max="14" step="0.5" value="4" /></label>
    <span id="selectedEdgeInfo" style="font-size:12px;color:#6b7280;">未选中线条</span>
    <label style="font-size:13px;">突变圆颜色 <input id="nodeColor" type="color" value="#3b82f6" />
    </label>
    <label style="font-size:13px;">突变字体颜色 <input id="nodeFontColor" type="color" value="#1f2937" /></label>
    <label style="font-size:13px;">所有突变圆大小 <input id="nodeSize" type="range" min="50" max="200" step="5" value="100" /></label>
    <span id="selectedNodeInfo" style="font-size:12px;color:#6b7280;">未选中突变节点</span>
    <button id="disperseBtn" style="padding:4px 10px;cursor:pointer;">分散节点防重叠</button>
  </div>
  <div id="chart" style="width:100%;height:920px;"></div>
  <script>
    const defaultData = __PAYLOAD__;
    let currentData = structuredClone(defaultData);
    let selectedEdgeIndex = null;
    let selectedNodeId = null;
    let nodeScaleMode = 'log10';
    let layoutMode = 'force';
    let useCountColorMode = true;
    let globalNodeSizeFactor = 1.0;
    let viewMode = 'cooccurrence';
    let correlationFloor = 0;

    function nodeSizeByMode(value, mode, minSize=9, maxSize=68) {
      if (!value || value <= 0) return minSize;
      if (mode === 'log2') {
        const v = minSize + (Math.log2(value + 1) * 4.2);
        return Math.min(Math.max(v, minSize), maxSize);
      }
      if (mode === 'linear') {
        const maxCount = Math.max(...currentData.nodes.map(n => n.count), 1);
        const ratio = value / maxCount;
        return minSize + ratio * (maxSize - minSize);
      }
      const v = minSize + (Math.log10(value + 1) * 12);
      return Math.min(Math.max(v, minSize), maxSize);
    }

    
    function lerp(a, b, t) { return a + (b - a) * t; }

    function countToColor(count, minCount, maxCount) {
      const tRaw = (count - minCount) / Math.max(maxCount - minCount, 1);
      const t = Math.min(Math.max(tRaw, 0), 1);
      // 浅蓝 -> 深蓝，数量越大颜色越深
      const light = [219, 234, 254];
      const dark = [30, 58, 138];
      const r = Math.round(lerp(light[0], dark[0], t));
      const g = Math.round(lerp(light[1], dark[1], t));
      const b = Math.round(lerp(light[2], dark[2], t));
      return `rgb(${r},${g},${b})`;
    }

    function buildGraphFromRows(rows) {
      const nodeCounts = new Map();
      const edgeCounts = new Map();
      for (const row of rows) {
        const mutationType = String(row['突变类型'] ?? row['mutation_type'] ?? '').trim();
        const countRaw = String(row['数量'] ?? row['count'] ?? '').replace(/,/g, '').trim();
        if (!mutationType || !countRaw) continue;
        const count = Number(countRaw);
        if (!Number.isFinite(count) || count <= 0) continue;

        const muts = mutationType.split('/').map(x => x.trim()).filter(Boolean);
        for (const m of muts) nodeCounts.set(m, (nodeCounts.get(m) || 0) + count);
        const uniq = [...new Set(muts)].sort();
        for (let i = 0; i < uniq.length; i++) {
          for (let j = i + 1; j < uniq.length; j++) {
            const key = `${uniq[i]}|||${uniq[j]}`;
            edgeCounts.set(key, (edgeCounts.get(key) || 0) + count);
          }
        }
      }

      const maxCount = Math.max(...Array.from(nodeCounts.values()), 1);
      const nodes = Array.from(nodeCounts.entries()).sort((a,b)=>b[1]-a[1]).map(([id, count]) => {
        const ratio = count / maxCount;
        const r = Math.floor(56 + ratio * 180), g = Math.floor(130 - ratio * 60), b = Math.floor(230 - ratio * 180);
        return { id, label: id, count, size: 12, color: `rgb(${r},${g},${b})`, base_color: `rgb(${r},${g},${b})`, font_color: "#1f2937", hover: `位点: ${id}<br>累计数量: ${count}` };
      });

      const edges = Array.from(edgeCounts.entries()).map(([k, count]) => {
        const [source, target] = k.split('|||');
        return { source, target, count, width: Math.max(0.8, Math.log10(count + 1) * 1.4), color: 'rgba(204,102,51,0.42)' };
      }).sort((a,b)=>b.count-a.count);

      return { nodes, edges };
    }

    function forceLayout(nodes, edges, iterations=260) {
      const ids = nodes.map(n => n.id);
      const n = Math.max(ids.length, 1), k = Math.sqrt(1 / n);
      const pos = {}, disp = {};
      for (const id of ids) { pos[id] = [Math.random() - 0.5, Math.random() - 0.5]; disp[id] = [0, 0]; }
      const maxEdge = Math.max(...edges.map(e => e.count), 1);
      let t = 0.2, cooling = t / Math.max(iterations, 1);

      for (let iter = 0; iter < iterations; iter++) {
        for (const id of ids) disp[id] = [0, 0];
        for (let i=0;i<ids.length;i++) {
          const v = ids[i];
          for (let j=i+1;j<ids.length;j++) {
            const u = ids[j];
            const dx = pos[v][0]-pos[u][0], dy = pos[v][1]-pos[u][1];
            const dist = Math.sqrt(dx*dx+dy*dy)+1e-6;
            const rep = (k*k)/dist;
            const rx = dx/dist*rep, ry = dy/dist*rep;
            disp[v][0]+=rx; disp[v][1]+=ry; disp[u][0]-=rx; disp[u][1]-=ry;
          }
        }
        for (const e of edges) {
          const v=e.source, u=e.target;
          if (!pos[v] || !pos[u]) continue;
          const dx = pos[v][0]-pos[u][0], dy = pos[v][1]-pos[u][1];
          const dist = Math.sqrt(dx*dx+dy*dy)+1e-6;
          const weight = 0.7 + (e.count/maxEdge)*1.8;
          const attr = (dist*dist/k)*weight;
          const ax = dx/dist*attr, ay = dy/dist*attr;
          disp[v][0]-=ax; disp[v][1]-=ay; disp[u][0]+=ax; disp[u][1]+=ay;
        }
        for (const id of ids) {
          const dx=disp[id][0], dy=disp[id][1], dlen=Math.sqrt(dx*dx+dy*dy)+1e-6;
          pos[id][0]+=(dx/dlen)*Math.min(Math.abs(dx), t);
          pos[id][1]+=(dy/dlen)*Math.min(Math.abs(dy), t);
          pos[id][0]=Math.max(-1, Math.min(1, pos[id][0]));
          pos[id][1]=Math.max(-1, Math.min(1, pos[id][1]));
        }
        t -= cooling;
      }
      return pos;
    }


    function circularLayout(nodes) {
      const pos = {};
      const total = Math.max(nodes.length, 1);
      const radius = 0.78;
      nodes.forEach((n, i) => {
        const angle = (Math.PI * 2 * i) / total;
        pos[n.id] = [Math.cos(angle) * radius, Math.sin(angle) * radius];
      });
      return pos;
    }

    function radialLayout(nodes) {
      const sorted = [...nodes].sort((a,b)=>b.count-a.count);
      const pos = {};
      if (!sorted.length) return pos;
      pos[sorted[0].id] = [0, 0];
      const layers = [[], [], []];
      sorted.slice(1).forEach((n, idx) => {
        if (idx % 3 === 0) layers[0].push(n);
        else if (idx % 3 === 1) layers[1].push(n);
        else layers[2].push(n);
      });
      const radii = [0.36, 0.62, 0.88];
      layers.forEach((layer, li) => {
        const total = Math.max(layer.length, 1);
        layer.forEach((n, i) => {
          const angle = (Math.PI * 2 * i) / total;
          pos[n.id] = [Math.cos(angle) * radii[li], Math.sin(angle) * radii[li]];
        });
      });
      return pos;
    }

    
    function mutationPosition(nodeId) {
      const m = String(nodeId).match(/(\d+)/);
      return m ? Number(m[1]) : 0;
    }

    function chordLayout(nodes) {
      return circularLayout(nodes);
    }

    function hiveLayout(nodes) {
      const sorted = [...nodes].sort((a,b)=>b.count-a.count);
      const pos = {};
      const axes = [0, (2*Math.PI)/3, (4*Math.PI)/3];
      sorted.forEach((n, i) => {
        const axis = i % 3;
        const t = (i + 1) / (sorted.length + 1);
        const r = 0.22 + t * 0.72;
        pos[n.id] = [Math.cos(axes[axis]) * r, Math.sin(axes[axis]) * r];
      });
      return pos;
    }

    function arcLineLayout(nodes) {
      const sorted = [...nodes].sort((a,b)=>mutationPosition(a.id)-mutationPosition(b.id));
      const pos = {};
      const n = Math.max(sorted.length, 1);
      sorted.forEach((node, i) => {
        const x = -0.95 + (i / Math.max(1, n-1)) * 1.9;
        pos[node.id] = [x, -0.88];
      });
      return pos;
    }

    function buildHeatmapData(data) {
      const nodes = [...data.nodes].sort((a,b)=>b.count-a.count);
      const idx = new Map(nodes.map((n,i)=>[n.id,i]));
      const n = nodes.length;
      const matrix = Array.from({length:n}, ()=>Array(n).fill(0));
      data.edges.forEach(e => {
        const i = idx.get(e.source), j = idx.get(e.target);
        if (i == null || j == null) return;
        matrix[i][j] = e.count;
        matrix[j][i] = e.count;
      });
      nodes.forEach((node, i) => { matrix[i][i] = node.count; });
      return { labels: nodes.map(n=>n.id), matrix };
    }

    function buildVennStats(data) {
      const topNodes = [...data.nodes].sort((a,b)=>b.count-a.count).slice(0, 3);
      if (topNodes.length < 2) return null;
      const edgeMap = new Map();
      data.edges.forEach(e => {
        const k = [e.source, e.target].sort().join('|||');
        edgeMap.set(k, e.count);
      });
      const getPair = (a, b) => edgeMap.get([a, b].sort().join('|||')) || 0;
      const [a, b, c] = topNodes;
      const ab = getPair(a.id, b.id);
      const ac = c ? getPair(a.id, c.id) : 0;
      const bc = c ? getPair(b.id, c.id) : 0;
      const abc = c ? Math.min(ab, ac, bc) : 0;
      return { topNodes, ab, ac, bc, abc };
    }

    function getPositionsByLayoutMode(data) {
      if (viewMode === 'circle') return chordLayout(data.nodes);
      if (viewMode === 'chord') return chordLayout(data.nodes);
      if (viewMode === 'hive') return hiveLayout(data.nodes);
      if (viewMode === 'arc') return arcLineLayout(data.nodes);
      if (layoutMode === 'circular') return circularLayout(data.nodes);
      if (layoutMode === 'radial') return radialLayout(data.nodes);
      return data.positions || forceLayout(data.nodes, data.edges);
    }

    
    function applyNodeColorsByCount() {
      if (!useCountColorMode) return;
      const counts = currentData.nodes.map(n => n.count);
      const minCount = Math.min(...counts, 0);
      const maxCount = Math.max(...counts, 1);
      currentData.nodes.forEach(n => {
        if (n.manual_color) return;
        n.color = countToColor(n.count, minCount, maxCount);
      });
    }

    function applyNodeScale() {
      currentData.nodes.forEach(n => {
        if (typeof n.manual_size === 'number') {
          n.size = n.manual_size * globalNodeSizeFactor;
        } else {
          n.size = nodeSizeByMode(n.count, nodeScaleMode) * globalNodeSizeFactor;
        }
      });
    }

    function applyCorrelationOnEdges(data) {
      if (viewMode !== 'correlation') {
        data.edges.forEach(e => {
          e.display_width = e.width;
          e.display_color = e.color || 'rgba(204,102,51,0.42)';
          e.display_score = null;
        });
        return;
      }
      const nodeCountMap = new Map(data.nodes.map(n => [n.id, Math.max(1, n.count)]));
      data.edges.forEach(e => {
        const a = nodeCountMap.get(e.source) || 1;
        const b = nodeCountMap.get(e.target) || 1;
        const score = e.count / Math.sqrt(a * b);
        const norm = Math.min(1, Math.max(0, score));
        e.display_score = score;
        e.display_width = 1 + norm * 8;
        const alpha = 0.2 + norm * 0.75;
        e.display_color = `rgba(220,38,38,${alpha.toFixed(3)})`;
      });
    }

    
    function resolveNodeOverlap(positions, nodes, rounds=80) {
      const radiusMap = {};
      nodes.forEach(n => { radiusMap[n.id] = Math.max(0.02, (n.size || 10) / 220); });
      for (let iter = 0; iter < rounds; iter++) {
        let moved = false;
        for (let i = 0; i < nodes.length; i++) {
          const a = nodes[i].id;
          for (let j = i + 1; j < nodes.length; j++) {
            const b = nodes[j].id;
            const dx = positions[b][0] - positions[a][0];
            const dy = positions[b][1] - positions[a][1];
            const dist = Math.sqrt(dx*dx + dy*dy) + 1e-6;
            const minDist = radiusMap[a] + radiusMap[b] + 0.015;
            if (dist < minDist) {
              const push = (minDist - dist) * 0.5;
              const ux = dx / dist, uy = dy / dist;
              positions[a][0] -= ux * push; positions[a][1] -= uy * push;
              positions[b][0] += ux * push; positions[b][1] += uy * push;
              positions[a][0] = Math.max(-1, Math.min(1, positions[a][0]));
              positions[a][1] = Math.max(-1, Math.min(1, positions[a][1]));
              positions[b][0] = Math.max(-1, Math.min(1, positions[b][0]));
              positions[b][1] = Math.max(-1, Math.min(1, positions[b][1]));
              moved = true;
            }
          }
        }
        if (!moved) break;
      }
      return positions;
    }

    function render(data) {
      applyNodeColorsByCount();
      applyNodeScale();
      applyCorrelationOnEdges(data);

      if (viewMode === 'venn') {
        const stats = buildVennStats(data);
        if (!stats) {
          Plotly.newPlot('chart', [], {title: '网络韦恩图：数据不足（至少需要2个位点）'}, {responsive:true, displaylogo:false});
          return;
        }
        const circles = [
          {x: -0.28, y: 0.08, fill: 'rgba(59,130,246,0.30)', node: stats.topNodes[0]},
          {x:  0.28, y: 0.08, fill: 'rgba(249,115,22,0.30)', node: stats.topNodes[1]},
          {x:  0.00, y: -0.26, fill: 'rgba(16,185,129,0.30)', node: stats.topNodes[2]},
        ].filter(v => !!v.node);

        const shapes = circles.map((c) => ({
          type: 'circle', xref: 'x', yref: 'y',
          x0: c.x - 0.42, x1: c.x + 0.42, y0: c.y - 0.42, y1: c.y + 0.42,
          fillcolor: c.fill, line: {color: 'rgba(31,41,55,0.60)', width: 1.5},
        }));

        const labels = circles.map((c) => ({
          x: c.x, y: c.y + 0.44, text: `${c.node.id} (${c.node.count})`,
          showarrow: false, font: {size: 13, color: '#111827'}
        }));

        const pairTexts = [
          {x: 0.00, y: 0.22, text: `A∩B: ${stats.ab}`},
          {x: -0.15, y: -0.08, text: `A∩C: ${stats.ac}`},
          {x: 0.15, y: -0.08, text: `B∩C: ${stats.bc}`},
        ];
        if (stats.topNodes.length === 3) pairTexts.push({x: 0.00, y: 0.02, text: `A∩B∩C: ${stats.abc}`});

        Plotly.newPlot('chart', [{
          x: pairTexts.map(v => v.x), y: pairTexts.map(v => v.y), mode: 'text', type: 'scatter',
          text: pairTexts.map(v => v.text), textfont: {size: 14, color: '#1f2937'}, hoverinfo: 'skip', showlegend: false
        }], {
          title: '网络韦恩图（Top3 高频位点交集概览）',
          xaxis: {visible: false, range: [-1.1, 1.1]},
          yaxis: {visible: false, range: [-1.1, 1.1], scaleanchor: 'x', scaleratio: 1},
          margin: {l:40,r:40,t:70,b:40}, shapes, annotations: labels
        }, {responsive:true, displaylogo:false});
        return;
      }

      if (viewMode === 'heatmap') {
        const hm = buildHeatmapData(data);
        Plotly.newPlot('chart', [{
          z: hm.matrix,
          x: hm.labels,
          y: hm.labels,
          type: 'heatmap',
          colorscale: 'YlOrRd',
          hovertemplate: '位点X: %{x}<br>位点Y: %{y}<br>共现强度: %{z}<extra></extra>'
        }], {
          title: '突变共现矩阵热图',
          margin: {l: 90, r: 30, t: 60, b: 120},
          xaxis: {tickangle: -45},
          yaxis: {autorange: 'reversed'}
        }, {responsive:true, displaylogo:false});
        return;
      }

      const positions = getPositionsByLayoutMode(data);
      const needDisperse = ['network','cooccurrence','hive','chord','circle','correlation'].includes(viewMode);
      const dispersed = needDisperse ? resolveNodeOverlap(positions, data.nodes, 70) : positions;
      if (layoutMode === 'force' && ['network','cooccurrence','correlation'].includes(viewMode)) data.positions = dispersed;

      const visibleEdges = data.edges.filter(e => {
        if (viewMode !== 'correlation') return true;
        return (e.display_score || 0) >= correlationFloor;
      });

      const edgeShapes = visibleEdges.map((e, i) => {
        const x0 = dispersed[e.source][0], y0 = dispersed[e.source][1];
        const x1 = dispersed[e.target][0], y1 = dispersed[e.target][1];
        if (viewMode === 'arc') {
          const midX = (x0 + x1) / 2;
          const arcH = Math.abs(x1 - x0) * 0.55 + 0.05;
          const ctrlY = y0 + arcH;
          return {
            type: 'path',
            path: `M ${x0},${y0} Q ${midX},${ctrlY} ${x1},${y1}`,
            line: {color: e.color || 'rgba(204,102,51,0.42)', width: e.width},
            layer: 'below'
          };
        }
        if (viewMode === 'circle') {
          const mx = (x0 + x1) / 2;
          const my = (y0 + y1) / 2;
          const vx = x1 - x0;
          const vy = y1 - y0;
          const len = Math.sqrt(vx * vx + vy * vy) + 1e-6;
          const nx = -vy / len;
          const ny = vx / len;
          const curv = 0.10 + Math.min(0.25, len * 0.15);
          const cx = mx + nx * curv;
          const cy = my + ny * curv;
          return {
            type: 'path',
            path: `M ${x0},${y0} Q ${cx},${cy} ${x1},${y1}`,
            line: {color: e.display_color || e.color || 'rgba(204,102,51,0.42)', width: e.display_width || e.width},
            layer: 'below'
          };
        }
        return { type: 'line', x0, y0, x1, y1, line: {color: e.display_color || e.color || 'rgba(204,102,51,0.42)', width: e.display_width || e.width}, layer: 'below' };
      });

      const edgeHoverTrace = {
        x: visibleEdges.map(e => (dispersed[e.source][0] + dispersed[e.target][0]) / 2),
        y: visibleEdges.map(e => (dispersed[e.source][1] + dispersed[e.target][1]) / 2),
        mode: 'markers', type: 'scatter', hovertemplate: '%{text}<extra></extra>',
        text: visibleEdges.map((e,i) => `[${i}] ${e.source} ↔ ${e.target}<br>共现数量: ${e.count}<br>${viewMode==='correlation' ? '相关性: '+(e.display_score||0).toFixed(3) : '宽度: '+(e.display_width||e.width).toFixed(2)}`),
        marker: {size: 12, opacity: 0}, showlegend: false
      };

      const nodeTrace = {
        x: data.nodes.map(n => dispersed[n.id][0]), y: data.nodes.map(n => dispersed[n.id][1]),
        mode: 'markers+text', type: 'scatter', text: data.nodes.map(n => n.label), textposition: 'middle center',
        hovertemplate: '%{customdata}<extra></extra>', customdata: data.nodes.map(n => n.hover),
        marker: {size: data.nodes.map(n => n.size), color: data.nodes.map(n => n.color), opacity: 0.95, line: {color: 'rgba(80,80,80,0.8)', width: 1}},
        textfont: {color: data.nodes.map(n => n.font_color || '#1f2937'), size: 12},
        showlegend: false
      };

      Plotly.newPlot('chart', [nodeTrace, edgeHoverTrace], {
        title: `病毒突变位点图（模式: ${viewMode} ｜ 节点缩放: ${nodeScaleMode} ｜ 布局: ${layoutMode}）`,
        paper_bgcolor: '#ffffff', plot_bgcolor: '#ffffff',
        xaxis: {showgrid: true, gridcolor: '#efefef', zeroline: false},
        yaxis: {showgrid: true, gridcolor: '#efefef', zeroline: false, scaleanchor: 'x', scaleratio: 1},
        margin: {l: 50, r: 40, t: 70, b: 40}, shapes: edgeShapes, hovermode: 'closest'
      }, {responsive: true, displaylogo: false});

      const chart = document.getElementById('chart');
      chart.on('plotly_click', (eventData) => {
        const pt = eventData?.points?.[0];
        if (!pt) return;

        if (pt.curveNumber === 1) { // 线条中点trace
          selectedEdgeIndex = pt.pointIndex;
          const edge = visibleEdges[selectedEdgeIndex];
          document.getElementById('selectedEdgeInfo').textContent = `已选中线条: ${edge.source} ↔ ${edge.target}`;
          document.getElementById('edgeWidth').value = edge.width;
          document.getElementById('edgeColor').value = rgbaToHex(edge.color || 'rgba(204,102,51,0.42)');
          return;
        }

        if (pt.curveNumber === 0) { // 节点trace
          selectedNodeId = currentData.nodes[pt.pointIndex]?.id ?? null;
          const node = currentData.nodes.find(n => n.id === selectedNodeId);
          if (!node) return;
          document.getElementById('selectedNodeInfo').textContent = `已选中突变节点: ${node.id}`;
          document.getElementById('nodeColor').value = rgbaToHex(node.color || '#3b82f6');
          document.getElementById('nodeFontColor').value = rgbaToHex(node.font_color || '#1f2937');
          
        }
      });
    }

    function rgbaToHex(rgba) {
      const m = String(rgba).match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
      if (!m) return '#cc6633';
      const toHex = (n) => Number(n).toString(16).padStart(2, '0');
      return `#${toHex(m[1])}${toHex(m[2])}${toHex(m[3])}`;
    }

    function applyEdgeStyleFromControls() {
      if (selectedEdgeIndex == null) {
        alert('请先点击一条线（线段中点区域）再调整颜色和粗细。');
        return;
      }
      const visibleEdges = currentData.edges.filter(e => {
        if (viewMode !== 'correlation') return true;
        return (e.display_score || 0) >= correlationFloor;
      });
      const targetEdge = visibleEdges[selectedEdgeIndex];
      if (!targetEdge) {
        alert('当前筛选条件下没有可编辑的线条。');
        return;
      }
      const colorHex = document.getElementById('edgeColor').value;
      const widthVal = Number(document.getElementById('edgeWidth').value);
      const r = parseInt(colorHex.slice(1,3),16), g = parseInt(colorHex.slice(3,5),16), b = parseInt(colorHex.slice(5,7),16);
      targetEdge.color = `rgba(${r},${g},${b},0.75)`;
      targetEdge.width = widthVal;
      applyGlobalNodeSizeFromControls();
    }

    function applyNodeColorFromControls() {
      if (!selectedNodeId) {
        alert('请先点击一个突变节点，再调整圆形颜色。');
        return;
      }
      const node = currentData.nodes.find(n => n.id === selectedNodeId);
      if (!node) return;
      const colorHex = document.getElementById('nodeColor').value;
      const fontHex = document.getElementById('nodeFontColor').value;
      const r = parseInt(colorHex.slice(1,3),16), g = parseInt(colorHex.slice(3,5),16), b = parseInt(colorHex.slice(5,7),16);
      const fr = parseInt(fontHex.slice(1,3),16), fg = parseInt(fontHex.slice(3,5),16), fb = parseInt(fontHex.slice(5,7),16);
      node.color = `rgb(${r},${g},${b})`;
      node.font_color = `rgb(${fr},${fg},${fb})`;
      node.manual_color = true;
      render(currentData);
    }

    function applyGlobalNodeSizeFromControls() {
      globalNodeSizeFactor = Number(document.getElementById('nodeSize').value) / 100;
      render(currentData);
    }

    document.getElementById('sizeScaleMode').addEventListener('change', (e) => {
      nodeScaleMode = e.target.value;
      applyGlobalNodeSizeFromControls();
    });

    document.getElementById('layoutMode').addEventListener('change', (e) => {
      layoutMode = e.target.value;
      render(currentData);
    });

    document.getElementById('viewMode').addEventListener('change', (e) => {
      viewMode = e.target.value;
      correlationFloor = viewMode === 'correlation' ? 0.12 : 0;
      render(currentData);
    });

    document.getElementById('countColorMode').addEventListener('change', (e) => {
      useCountColorMode = e.target.checked;
      if (useCountColorMode) {
        currentData.nodes.forEach(n => { if (!n.manual_color) delete n.color; });
      }
      applyGlobalNodeSizeFromControls();
    });

    document.getElementById('edgeColor').addEventListener('input', applyEdgeStyleFromControls);
    document.getElementById('edgeWidth').addEventListener('input', applyEdgeStyleFromControls);
    document.getElementById('nodeColor').addEventListener('input', applyNodeColorFromControls);
    document.getElementById('nodeFontColor').addEventListener('input', applyNodeColorFromControls);
    document.getElementById('nodeSize').addEventListener('input', applyGlobalNodeSizeFromControls);
    document.getElementById('disperseBtn').addEventListener('click', () => {
      currentData.positions = forceLayout(currentData.nodes, currentData.edges, 420);
      applyGlobalNodeSizeFromControls();
    });

    document.getElementById('fileInput').addEventListener('change', async (evt) => {
      const file = evt.target.files?.[0];
      if (!file) return;
      try {
        const buf = await file.arrayBuffer();
        const workbook = XLSX.read(buf, { type: 'array' });
        const sheet = workbook.Sheets[workbook.SheetNames[0]];
        const rows = XLSX.utils.sheet_to_json(sheet, { defval: '' });
        const graph = buildGraphFromRows(rows);
        if (!graph.nodes.length) {
          alert('未解析到有效数据，请确认Excel列名包含“突变类型/数量/比例”。');
          return;
        }
        currentData = { ...graph, positions: forceLayout(graph.nodes, graph.edges) };
        selectedEdgeIndex = null;
        selectedNodeId = null;
        document.getElementById('selectedEdgeInfo').textContent = '未选中线条';
        document.getElementById('selectedNodeInfo').textContent = '未选中突变节点';
        applyGlobalNodeSizeFromControls();
      } catch (e) {
        console.error(e);
        alert('文件解析失败，请检查Excel/CSV格式。');
      }
    });

    document.getElementById('resetBtn').addEventListener('click', () => {
      currentData = structuredClone(defaultData);
      selectedEdgeIndex = null;
      selectedNodeId = null;
      document.getElementById('selectedEdgeInfo').textContent = '未选中线条';
      document.getElementById('selectedNodeInfo').textContent = '未选中突变节点';
      applyGlobalNodeSizeFromControls();
    });

    applyGlobalNodeSizeFromControls();
  </script>
</body>
</html>
"""
    output_path.write_text(html.replace("__PAYLOAD__", payload_json), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="根据突变类型统计表生成交互式共现网络图（Plotly）")
    parser.add_argument("--input", required=True, help="输入文件路径（TSV/CSV/空格分隔文本）")
    parser.add_argument("--output", default="mutation_network.html", help="输出 HTML 文件")
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        raise FileNotFoundError(f"输入文件不存在: {input_path}")

    records = load_records(input_path)
    graph = build_cooccurrence_graph(records)
    output_path = Path(args.output)
    write_plotly_html(graph, output_path)
    print(f"已生成共现网络图: {output_path.resolve()}")


if __name__ == "__main__":
    main()
