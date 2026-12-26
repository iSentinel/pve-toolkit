/* PVE Toolkit Core: charts from the RRD data of PVE. */
(function () {
    'use strict';
    var S = window.PVEToolkit;
    S.base64Json = function (value) {
        return window.btoa(unescape(encodeURIComponent(JSON.stringify(value || []))));
    };
    S.loadNodeRrd = function (node, timeframe, cb, fail) {
        S.clusterApi('/nodes/'+encodeURIComponent(node)+'/rrddata'+S.query({timeframe:timeframe,cf:'AVERAGE'}), cb, fail);
    };
    // Unknown RRD samples are gaps, never measurements of zero utilization.
    S.rrdNumber = function (value) {
        if (value === null || value === undefined || typeof value === 'boolean' || String(value).trim() === '') { return null; }
        var n = Number(value); return isFinite(n) && n >= 0 ? n : null;
    };
    S.rrdPoints = function (rows) {
        var points=[];
        Ext.Array.each(rows||[],function(row){
            if(!row||!S.rrdNumber(row.time)){return;}
            var cpu=S.rrdNumber(row.cpu),used=S.rrdNumber(row.memused === undefined ? row.mem : row.memused),total=S.rrdNumber(row.memtotal === undefined ? row.maxmem : row.memtotal);
            points.push({time:Number(row.time),cpu:cpu===null?null:cpu*100,mem:used!==null&&total>0?S.pct(used,total):null,
                usedMem:used,maxmem:total,maxcpu:S.rrdNumber(row.maxcpu),netin:S.rrdNumber(row.netin),netout:S.rrdNumber(row.netout)});
        });
        return points.sort(function(a,b){return a.time-b.time;});
    };
    S.aggregateRrd = function (nodes, timeframe, cb) {
        var pending=nodes.length,buckets={},errors=[];
        if(!pending){cb([],errors);return;}
        Ext.Array.each(nodes,function(node){
            S.loadNodeRrd(node,timeframe,function(rows){
                Ext.Array.each(S.rrdPoints(rows),function(row){
                    var b=buckets[row.time]=buckets[row.time]||{time:row.time,cpuUsed:0,maxcpu:0,mem:0,maxmem:0,cpuNodes:0,memNodes:0};
                    if(row.cpu!==null&&row.maxcpu>0){b.cpuUsed+=row.cpu*row.maxcpu;b.maxcpu+=row.maxcpu;b.cpuNodes+=1;}
                    if(row.mem!==null){b.mem+=row.usedMem;b.maxmem+=row.maxmem;b.memNodes+=1;}
                });
                pending-=1;if(!pending){finish();}
            },function(r){errors.push(node+': '+((r&&r.htmlStatus)||'RRD unavailable'));pending-=1;if(!pending){finish();}});
        });
        function finish(){
            var points=[];
            Ext.Object.each(buckets,function(key,b){points.push({time:b.time,
                cpu:b.cpuNodes===nodes.length?b.cpuUsed/b.maxcpu:null,
                mem:b.memNodes===nodes.length?S.pct(b.mem,b.maxmem):null});});
            points.sort(function(a,b){return a.time-b.time;});cb(points,errors);
        }
    };
    S.historyChart = function (points, note) {
        points=(points||[]).slice().sort(function(a,b){return a.time-b.time;});
        var available=Ext.Array.filter(points,function(p){return S.rrdNumber(p.cpu)!==null||S.rrdNumber(p.mem)!==null;});
        if(!available.length){return S.statusHtml('warning',(note?note+' · ':'')+'No complete RRD measurements are available for the selected scope/time range.');}
        var w=920,h=236,padL=44,padR=14,padT=14,padB=30,innerW=w-padL-padR,innerH=h-padT-padB;
        var first=points[0].time,last=points[points.length-1].time,step=Infinity;
        Ext.Array.each(points,function(p,i){if(i&&p.time>points[i-1].time){step=Math.min(step,p.time-points[i-1].time);}});
        function path(field){
            var out=[],connected=false,previous=null;
            Ext.Array.each(points,function(row){
                var value=S.rrdNumber(row[field]);
                if(value===null){connected=false;return;}
                if(previous!==null&&row.time-previous>step*1.5){connected=false;}
                var v=Math.min(100,value),x=padL+(last===first?innerW/2:(row.time-first)/(last-first)*innerW),y=padT+(1-v/100)*innerH;
                out.push((connected?'L':'M')+x.toFixed(1)+' '+y.toFixed(1));connected=true;previous=row.time;
                // A zero-length line with round caps keeps isolated samples visible.
                out.push('L'+x.toFixed(1)+' '+y.toFixed(1));
            });return out.join(' ');
        }
        function label(ts){return Ext.Date.format(new Date(ts*1000),'m-d H:i');}
        var grid=[],i;for(i=0;i<=4;i+=1){var y=padT+(i/4)*innerH,val=100-i*25;grid.push('<line x1="'+padL+'" y1="'+y+'" x2="'+(w-padR)+'" y2="'+y+'" class="pvetk-suite-chart-grid"/><text x="4" y="'+(y+4)+'">'+val+'%</text>');}
        return '<div class="pvetk-suite-history"><div class="pvetk-suite-chart-legend"><span><i class="cpu"></i>CPU</span><span><i class="ram"></i>Memory</span><span class="pvetk-suite-muted">'+S.escape(note||'RRD AVERAGE')+' · Gaps mean unavailable samples</span></div><svg viewBox="0 0 '+w+' '+h+'" role="img" aria-label="RRD CPU and memory history">'+grid.join('')+'<path d="'+path('cpu')+'" class="pvetk-suite-chart-line cpu" stroke-linecap="round"/><path d="'+path('mem')+'" class="pvetk-suite-chart-line ram" stroke-linecap="round"/><text x="'+padL+'" y="'+(h-6)+'">'+S.escape(label(first))+'</text><text text-anchor="end" x="'+(w-padR)+'" y="'+(h-6)+'">'+S.escape(label(last))+'</text></svg></div>';
    };
}());
