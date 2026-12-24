import os,math,requests; os.makedirs('out/t',exist_ok=True); open('out/log.txt','w').write('x')
def t(la,lo,z): n=2**z; return int((lo+180)/360*n),int((1-math.asinh(math.tan(math.radians(la)))/math.pi)/2*n)
for z in (10,11):
    a,b=t(-11.6,-77.6,z); c,d=t(-12.45,-76.5,z)
    for x in range(a,c+1):
        for y in range(b,d+1):
            r=requests.get(f'https://tile.openstreetmap.org/{z}/{x}/{y}.png',headers={'User-Agent':'mapa-vista-previa/1.0'})
            if r.ok: open(f'out/t/{z}_{x}_{y}.png','wb').write(r.content)
