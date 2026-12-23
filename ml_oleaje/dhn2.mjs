import fs from 'fs';import {nivelesDHN,zonasDelTexto} from '/home/claude/cmp/t/e.mjs';
const {avisos:A}=JSON.parse(fs.readFileSync('avisos_todos.json'));let mal=0;
for(const a of A){const L=nivelesDHN([a]);const v=Object.values(L);if(v.length<12||v.some(x=>x===null)){mal++;if(mal<9)console.log(a.numero,a.valido_desde,a.valido_hasta,v.length,'nulos',v.filter(x=>!x).length)}}
const L=nivelesDHN(A);console.log('avisos',A.length,'con algo sin entender',mal,'tramos',Object.keys(L).length,'nulos',Object.values(L).filter(x=>!x).length);
fs.writeFileSync('dhn.json',JSON.stringify(L));
