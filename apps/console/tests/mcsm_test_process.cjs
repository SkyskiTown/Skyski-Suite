// Only a test process: reads text from stdin, writes a PID and replies with a marker.
const fs=require('node:fs');
const readline=require('node:readline');
fs.writeFileSync('browser-process.pid',String(process.pid));
function exit(){try{fs.unlinkSync('browser-process.pid')}catch{}process.exit(0)}
process.on('SIGTERM',exit);process.on('SIGINT',exit);
const lines=readline.createInterface({input:process.stdin});
lines.on('line',line=>{
  if(line.trim()==='stop'){exit();return}
  fs.writeFileSync('browser-command.txt',line);
  console.log('SKYSKI_ECHO:'+line);
});
lines.on('close',exit);
console.log('SKYSKI_PROCESS_READY');
