// Unified chart used by every station window (approved 2026-12-15).
// Title + current value, left scale (hi/lo), dashed threshold line, red bands = outages,
// amber dots = points worse than threshold, footer "15 хв тому · мін/сер/макс · зараз".
function wave(n,b,a,s){var r=[];for(var i=0;i<n;i++)r.push(b+a*Math.sin(i*0.7+s)+a*0.6*Math.sin(i*1.9+s*2));return r}
function drawCharts(C){
document.querySelectorAll('.ch').forEach(function(el){var c=C[el.dataset.c];if(!c)return;var d=c.d,dec=c.dec||0;
var mn=Math.min.apply(null,d),mx=Math.max.apply(null,d),av=d.reduce(function(a,b){return a+b},0)/d.length;
var lo=c.lo!=null?c.lo:mn,hi=c.hi||Math.max(mx,c.th)*1.15;if(c.inv&&c.lo!=null&&c.th<lo)lo=c.th*0.9;
var W=280,H=60,y=function(v){return H-4-(v-lo)/(hi-lo)*(H-10)},x=function(i){return 26+i*(W-30)/(d.length-1)};
var bad=function(v){return c.inv?v<c.th:v>c.th};
var s='<svg viewBox="0 0 '+W+' '+H+'" width="100%" height="'+H+'">';
if(c.gap)s+='<rect x="'+x(c.gap[0])+'" y="2" width="'+(x(c.gap[1])-x(c.gap[0]))+'" height="'+(H-6)+'" fill="var(--bg-danger)"/>';
s+='<text x="0" y="10" font-size="10" fill="var(--text-muted)">'+hi.toFixed(dec)+'</text><text x="0" y="'+(H-3)+'" font-size="10" fill="var(--text-muted)">'+lo.toFixed(dec)+'</text>';
s+='<line x1="26" x2="'+W+'" y1="'+y(c.th)+'" y2="'+y(c.th)+'" stroke="var(--text-warning)" stroke-dasharray="4 3" stroke-width="1"/>';
var p='';d.forEach(function(v,i){p+=(i?'L':'M')+x(i).toFixed(1)+' '+y(v).toFixed(1)});
s+='<path d="'+p+' L'+x(d.length-1)+' '+(H-4)+' L26 '+(H-4)+' Z" fill="var(--fill-success)" opacity=".12"/>';
s+='<path d="'+p+'" fill="none" stroke="var(--fill-success)" stroke-width="1.5"/>';
d.forEach(function(v,i){if(bad(v))s+='<circle cx="'+x(i)+'" cy="'+y(v)+'" r="2.5" fill="var(--fill-warning)"/>'});
s+='<circle cx="'+x(d.length-1)+'" cy="'+y(d[d.length-1])+'" r="3" fill="var(--fill-success)"/></svg>';
el.innerHTML='<div class="top"><b>'+c.t+'</b><span class="now">'+d[d.length-1].toFixed(dec)+'</span><small>'+c.u+' зараз</small></div>'+s+
'<div class="ft"><span>15 хв тому</span><span>мін '+mn.toFixed(dec)+' · сер '+av.toFixed(dec)+' · макс '+mx.toFixed(dec)+'</span><span>зараз</span></div>';});
}
