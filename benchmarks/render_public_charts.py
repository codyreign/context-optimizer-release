"""Regenerate or verify the public measurement charts; standard library only."""
import argparse
import html
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def txt(x,y,s,sz=17,color='#dce9f4',w='400'):
 return f'<text x="{x}" y="{y}" font-family="Segoe UI,Arial,sans-serif" font-size="{sz}" fill="{color}" font-weight="{w}">{html.escape(str(s))}</text>'
def graph(title,sub,data):
 H=155+len(data)*125;out=[f'<svg xmlns="http://www.w3.org/2000/svg" width="940" height="{H}" viewBox="0 0 940 {H}"><rect width="940" height="{H}" rx="18" fill="#0b1b2a"/>',txt(35,43,title,27,'#fff','700'),txt(35,74,sub,15,'#a9c3d7')]
 m=max(max(a,z) for _,a,z in data)
 for i,(label,a,z) in enumerate(data):
  assert a>0 and z>=0
  y=105+i*125;delta=100*(a-z)/a; color='#71e2c5' if delta>=0 else '#ffb27c'
  out.extend([txt(35,y+15,label,20,'#ecf4f8','700'),txt(690,y+15,f'{abs(delta):.2f}% '+('smaller' if delta>=0 else 'larger'),19,color,'700')])
  for j,(v,col,lab) in enumerate([(a,'#557a96','Reference'),(z,color,'Focused')]):
   yy=y+30+j*32;out.extend([txt(35,yy+18,lab,14),f'<rect x="145" y="{yy}" width="{max(2,560*v/m):.2f}" height="24" rx="5" fill="{col}"/>',txt(720,yy+18,f'{v:,} tokens',14)])
 out.extend([txt(35,H-18,'Each chart has its own measure and scale. Results are workload-specific.',13,'#a9c3d7'),'</svg>']);return ''.join(out)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--check',action='store_true');args=ap.parse_args()
 d=json.loads((ROOT/'benchmarks/results/public-measurements.json').read_text())
 a=d['provider_input_pairs'];s=d['local_source_text_receipts'];n=d['planner_counterexample']
 b=sum(x['baseline'] for x in a);f=sum(x['focused'] for x in a)
 assert d['combined']['baseline']==b and d['combined']['focused']==f and d['combined']['saved']==b-f
 assert abs(d['combined']['percent']-100*(b-f)/b)<1e-8
 charts={'provider-input.svg':graph('Measured provider input','Two matched tasks; both arms independently verified.',[(x['task'],x['baseline'],x['focused']) for x in a]+[('Combined',b,f)]),'source-text.svg':graph('Local source-text reduction','Distinct source baseline vs every returned excerpt; not total provider input.',[(x['task'],x['baseline'],x['focused']) for x in s]),'planner-counterexample.svg':graph('When an extra model planner costs more','Actual provider input with planning and answering both counted; both correct.',[('Separate planner + answer',n['baseline'],n['focused'])])}
 for name,v in charts.items():
  path=ROOT/'assets'/name
  if args.check:
   assert path.read_text(encoding='utf-8')==v, f'Chart drift: {name}'
  else:path.write_text(v,encoding='utf-8',newline='')
 print(f"{len(charts)} measurement charts verified" if args.check else f"{len(charts)} charts generated")
if __name__=='__main__':main()
