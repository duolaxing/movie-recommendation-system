const charts = {};

async function fetchDashboardData() {
    try {
        const response = await fetch('/api/dashboard_data');
        const res = await response.json();
        if (res.code === 200) {
            return res.data;
        }
        console.error("API error:", res.message);
        return null;
    } catch (e) {
        console.error("Fetch error:", e);
        return null;
    }
}

const GENRE_MAP = {};
function tr(g) { return GENRE_MAP[g] || g; }

const TITLE_MAP = {};

function trTitle(t) {
    return TITLE_MAP[t] || t;
}

let _enriching = false;
const _pendingTitles = new Set();
async function enrichTitleMap(titles) {
    const missing = titles.filter(t => t && !TITLE_MAP[t]);
    if (missing.length === 0) return;
    const chunkSize = 100;
    for (let i = 0; i < missing.length; i += chunkSize) {
        const chunk = missing.slice(i, i + chunkSize);
        try {
            const res = await fetch('/api/batch_translate_titles?titles=' + encodeURIComponent(chunk.join('|')));
            const json = await res.json();
            if (json.code === 200 && json.data) {
                Object.assign(TITLE_MAP, json.data);
            }
        } catch (_) {}
    }
}

const TAG_MAP = {};
function trTag(t) { return TAG_MAP[t?.toLowerCase()] || t; }

async function loadTagMap() {
    try {
        const response = await fetch('/static/tag_map.json');
        if (response.ok) {
            Object.assign(TAG_MAP, await response.json());
        }
    } catch (_) {}
}

async function loadTitleMap() {
    try {
        const response = await fetch('/static/title_map.json');
        if (response.ok) {
            const externalMap = await response.json();
            let isCorrupted = false;
            let firstVal = Object.values(externalMap)[0];
            let sameCount = 0;
            for (let k in externalMap) {
                if (externalMap[k] === firstVal) sameCount++;
            }
            if (sameCount > 10) isCorrupted = true;

            if (!isCorrupted) {
                Object.assign(TITLE_MAP, externalMap);
            }
        }
    } catch (e) {
        console.error("加载翻译字典失败", e);
    }
}

async function initCharts() {
    await loadTitleMap();
    await loadTagMap();
    const data = await fetchDashboardData();
    if (!data) return;

    const scatterTitles = (data.scatter || []).map(d => d.title);
    const topTitles = (data.top_movies || []).map(d => d.title);
    await enrichTitleMap([...new Set([...scatterTitles, ...topTitles])]);

    if (data.kpi) {
        document.getElementById('kpi-movies').innerText = data.kpi.total_movies?.toLocaleString() || 0;
        document.getElementById('kpi-users').innerText = data.kpi.total_users?.toLocaleString() || 0;
        document.getElementById('kpi-ratings').innerText = data.kpi.total_ratings?.toLocaleString() || 0;
        document.getElementById('kpi-avg').innerText = data.kpi.global_avg?.toFixed(2) || "0.00";
        document.getElementById('kpi-tags').innerText = data.kpi.total_tags?.toLocaleString() || 0;
    }

    const colorPalette = ['#32c5ff', '#00f2fe', '#36cfc9', '#ab82ff', '#ff85c0', '#73d13d', '#1e5f88'];
    const axisColor = '#9bb3ff';
    const gridStyle = { top: 40, right: 20, bottom: 65, left: 50 };

    charts.typeDist = echarts.init(document.getElementById('chart-type-dist'));
    charts.typeDist.setOption({
        color: colorPalette,
        tooltip: { trigger: 'item', formatter: '{b}: {c} 部 ({d}%)' },
        series: [{
            type: 'pie',
            radius: ['35%', '65%'],
            itemStyle: { borderRadius: 5, borderColor: '#111833', borderWidth: 2 },
            label: { color: '#c7d2ff', formatter: '{b}\n{d}%', fontSize: 11 },
            data: (data.type_dist || []).filter(d => d.genre !== 'IMAX').map(d => ({ name: tr(d.genre), value: d.count }))
        }]
    });

    charts.typeRating = echarts.init(document.getElementById('chart-type-rating'));

    let ratingData = (data.type_rating || []).filter(d => d.genre !== 'IMAX');

    charts.typeRating.setOption({
        tooltip: { trigger: 'axis' },
        grid: gridStyle,
        xAxis: { type: 'category', data: ratingData.map(d => tr(d.genre)), axisLabel: { color: axisColor, interval: 0, rotate: 45, fontSize: 11 } },
        yAxis: { type: 'value', min: 2.5, max: 4.5, axisLabel: { color: axisColor }, splitLine: { lineStyle: { color: '#1e2a52' } } },
        series: [{
            data: ratingData.map(d => d.avg_rating),
            type: 'bar',
            itemStyle: {
                color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    {offset: 0, color: '#32c5ff'},
                    {offset: 1, color: '#00f2fe'}
                ]),
                borderRadius: [4, 4, 0, 0]
            },
            label: { show: true, position: 'top', color: '#fff' }
        }]
    });

    charts.userRadar = echarts.init(document.getElementById('chart-user-radar'));
    const radarGenres = ["动作", "喜剧", "剧情", "科幻", "爱情", "惊悚"];
    const goodCounts = {};
    const badCounts = {};

    (data.heatmap || []).forEach(row => {
        if(radarGenres.includes(row.genre)) {
            if(!goodCounts[row.genre]) goodCounts[row.genre] = 0;
            if(!badCounts[row.genre]) badCounts[row.genre] = 0;
            if(['4.0-4.5', '4.5-5.0'].includes(row.rating_band)) {
                goodCounts[row.genre] += row.count;
            } else if(['0-2.5', '2.5-3.5'].includes(row.rating_band)) {
                badCounts[row.genre] += row.count;
            }
        }
    });

    let radarMax = Math.max(...Object.values(goodCounts), ...Object.values(badCounts)) * 1.1 || 1000;

    charts.userRadar.setOption({
        tooltip: { trigger: 'item' },
        legend: { data: ['高分好评倾向', '低分烂片倾向'], bottom: 0, textStyle: { color: '#c7d2ff', fontSize: 11 } },
        radar: {
            indicator: radarGenres.map(g => ({ name: g, max: radarMax })),
            splitLine: { lineStyle: { color: '#1e2a52' } },
            splitArea: { show: false },
            axisName: { color: '#9bb3ff', fontSize: 11 }
        },
        series: [{
            type: 'radar',
            data: [
                {
                    value: radarGenres.map(g => goodCounts[g] || 0),
                    name: '高分好评倾向',
                    itemStyle: { color: '#32c5ff' },
                    areaStyle: { color: 'rgba(50, 197, 255, 0.4)' }
                },
                {
                    value: radarGenres.map(g => badCounts[g] || 0),
                    name: '低分烂片倾向',
                    itemStyle: { color: '#ab82ff' },
                    areaStyle: { color: 'rgba(171, 130, 255, 0.4)' }
                }
            ]
        }]
    });

    charts.yearTrend = echarts.init(document.getElementById('chart-year-trend'));
    charts.yearTrend.setOption({
        tooltip: { trigger: 'axis' },
        legend: { data: ['年发行量', '年平均分'], textStyle: { color: '#c7d2ff' } },
        grid: { top: 60, right: 40, bottom: 40, left: 50 },
        xAxis: { type: 'category', data: (data.year_trend || []).map(d => d.release_year), axisLabel: { color: axisColor } },
        yAxis: [
            { type: 'value', name: '发行量', axisLabel: { color: axisColor }, splitLine: { show: false } },
            { type: 'value', name: '平均分', min: 2.0, max: 5.0, axisLabel: { color: axisColor }, splitLine: { lineStyle: { color: '#1e2a52', type: 'dashed' } } }
        ],
        series: [
            { name: '年发行量', type: 'line', smooth: true, areaStyle: { color: 'rgba(50,197,255,0.2)' }, itemStyle: { color: '#32c5ff' }, data: (data.year_trend || []).map(d => d.movie_count) },
            { name: '年平均分', type: 'line', yAxisIndex: 1, smooth: true, itemStyle: { color: '#ff85c0' }, data: (data.year_trend || []).map(d => d.avg_rating) }
        ]
    });

    charts.scatterHeat = echarts.init(document.getElementById('chart-scatter-heat'));
    charts.scatterHeat.setOption({
        tooltip: {
            formatter: function(p) {
                return `电影: <strong>${trTitle(p.value[2])}</strong><br>
                        评价 热度(人数): ${p.value[0]}<br>
                        平均得分: ${p.value[1]}`;
            }
        },
        grid: { top: 40, right: 30, bottom: 40, left: 50 },
        xAxis: { type: 'value', name: '评价人数', nameLocation: 'middle', nameGap: 25, axisLabel: { color: axisColor } },
        yAxis: { type: 'value', name: '评分', min: 1, max: 5, axisLabel: { color: axisColor }, splitLine: { lineStyle: { color: '#1e2a52' } } },
        series: [{ type: 'scatter', symbolSize: 6, itemStyle: { color: '#00f2fe', opacity: 0.6 }, data: (data.scatter || []).map(d => [d.rating_count, d.avg_rating, d.title]) }]
    });

    charts.heatmapCorr = echarts.init(document.getElementById('chart-heatmap-corr'));
    const hmTagsRaw = [...new Set((data.tag_heatmap || []).map(d => d.tag))];
    const hmTagsDesc = hmTagsRaw.map(t => trTag(t));
    const scoreBands = ['0-2.5', '2.5-3.5', '3.5-4.0', '4.0-4.5', '4.5-5.0'];
    const hmData = [];
    (data.tag_heatmap || []).forEach(row => {
        let rawIdx = hmTagsRaw.indexOf(row.tag);
        let sIdx = scoreBands.indexOf(row.rating_band);
        if(rawIdx >=0 && sIdx >=0) {
            let existing = hmData.find(d => d[0] === rawIdx && d[1] === sIdx);
            if (existing) { existing[2] += row.count; }
            else { hmData.push([rawIdx, sIdx, row.count]); }
        }
    });

    let maxHm = Math.max(...hmData.map(d => d[2]), 1);
    charts.heatmapCorr.setOption({
        tooltip: { position: 'top' },
        grid: { top: 30, right: 20, bottom: 55, left: 70 },
        xAxis: { type: 'category', data: hmTagsDesc, axisLabel: { color: axisColor, interval: 0, rotate: 30, fontSize: 11 } },
        yAxis: { type: 'category', data: scoreBands, axisLabel: { color: axisColor } },
        visualMap: { min: 0, max: maxHm, calculable: true, orient: 'horizontal', left: 'center', bottom: -10, inRange: { color: ['#1A3B70', '#00C8E8', '#00E5FF', '#4A41E8', '#7A2FE8'] }, textStyle: { color: '#fff' } },
        series: [{ type: 'heatmap', data: hmData, itemStyle: { borderColor: '#0b1020', borderWidth: 2 }, label: {show: true, color: '#fff'} }]
    });

    charts.tagWordcloud = echarts.init(document.getElementById('chart-tag-wordcloud'));
    charts.tagWordcloud.setOption({
        tooltip: { show: true },
        series: [{
            type: 'wordCloud',
            shape: 'circle',
            left: 'center',
            top: 'center',
            width: '90%',
            height: '90%',
            sizeRange: [12, 45],
            rotationRange: [-45, 45],
            textStyle: {
                color: function () {
                    return 'rgb(' + [
                        Math.round(Math.random() * 160 + 95),
                        Math.round(Math.random() * 160 + 95),
                        Math.round(Math.random() * 160 + 95)
                    ].join(',') + ')';
                }
            },
            data: (data.tag_wordcloud || [])
                .filter(d => d.tag?.toLowerCase() !== 'bd-r')
                .map(d => ({ name: trTag(d.tag), value: d.count }))
        }]
    });

    charts.topMovies = echarts.init(document.getElementById('chart-top-movies'));
    let top10Rev = (data.top_movies || []).slice().reverse();
    charts.topMovies.setOption({
        tooltip: {
            trigger: 'axis',
            formatter: function(params) {
                const item = params[0];
                const originalTitle = top10Rev[item.dataIndex].title;
                return `电影: <strong>${trTitle(originalTitle)}</strong><br>
                        平均得分: ${item.value}`;
            }
        },
        grid: { top: 20, right: 40, bottom: 20, left: 110 },
        xAxis: { type: 'value', min: 3.5, show: false },
        yAxis: { type: 'category', data: top10Rev.map(d=>trTitle(d.title)), axisLabel: { color: axisColor, interval: 0, width:100, overflow:'truncate' }, axisTick: { show: false }, axisLine: { show: false } },
        series: [{ type: 'bar', data: top10Rev.map(d=>d.avg_rating), itemStyle: { color: '#36cfc9', borderRadius: [0, 4, 4, 0] }, label: { show: true, position: 'right', color: '#fff' } }]
    });

    charts.userActivity = echarts.init(document.getElementById('chart-user-activity'));
    const actOrder = ["11-50评", "51-100评", "101-300评", "300+评"];
    let actDict = {};
    (data.user_activity || []).forEach(d => actDict[d.activity_band] = d.count);

    charts.userActivity.setOption({
        tooltip: { trigger: 'axis' },
        grid: { top: 40, right: 20, bottom: 40, left: 50 },
        xAxis: { type: 'category', data: actOrder, axisLabel: { color: axisColor, interval: 0, fontSize: 11 } },
        yAxis: { type: 'value', name: '用户数', axisLabel: { color: axisColor }, splitLine: { lineStyle: { color: '#1e2a52' } } },
        series: [{
            type: 'bar',
            itemStyle: {
                color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    {offset: 0, color: '#ff85c0'},
                    {offset: 1, color: '#ab82ff'}
                ]),
                borderRadius: [4, 4, 0, 0]
            },
            data: actOrder.map(k => actDict[k] || 0)
        }]
    });

    window.addEventListener('resize', () => {
        Object.values(charts).forEach(chart => chart.resize());
    });
}

window.onload = initCharts;
