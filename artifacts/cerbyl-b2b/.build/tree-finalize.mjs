import {D,dir,sk,finalizePresentation,fontPolicy} from './common.mjs';
import path from 'node:path';
const tables=process.argv[3].split(',').map(Number);
let name=process.argv[2];
try{
let result=await finalizePresentation({workspaceDir:dir,sourcePresentationPath:dir+'/presentation/Cerbyl-B2B.pptx',candidatePath:D+'/tree-candidate.pptx',finalPath:dir+'/presentation/'+name+'.pptx',
pythonExecutable:process.env.RUNTIME_PYTHON,
integrityValidatorPath:sk+'/inspect_presentation_package_integrity.py',
layoutValidatorPath:sk+'/inspect_presentation_layout_geometry.py',
layoutArgs:['--cover-role','preserve','--expected-slide-size-emu','9144000,5143500','--validate-bullet-geometry',...tables.flatMap(n=>['--require-native-table-slide',String(n)])],
requiredNativeTableOwnerSlides:tables,requiredNativeChartOwnerSlides:[],fontPolicy,verifyArtifactToolImport:true,receiptPath:D+'/'+name+'.validation.json'});
console.log('Validated',result.finalPath);
}catch(e){ console.log(e.message.slice(0,2300));console.log(JSON.stringify(e).slice(0,2100));process.exitCode=1}


