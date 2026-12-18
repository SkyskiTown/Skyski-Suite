"""Run the actual paired release image candidates in isolated Linux CI."""
import os,subprocess,uuid
from pathlib import Path

class DockerProcess:
    def __init__(self,side,folder,env,log,extra_mounts=()):
        self.name="skyski-mcsm-test-"+side+"-"+uuid.uuid4().hex[:12]
        self.side=side
        folder=Path(folder)
        if side=="all-in-one":
            (folder/"web/logs").mkdir(parents=True,exist_ok=True)
            (folder/"daemon/logs").mkdir(parents=True,exist_ok=True)
        else:(folder/"logs").mkdir(exist_ok=True)
        args=["docker","run","--rm","--init","--network","host","--name",self.name,
              "--user",f"{os.getuid()}:{os.getgid()}","--security-opt","no-new-privileges",
              "--add-host","console.skyski.test:127.0.0.1",
              "--add-host","mcsm.skyski.test:127.0.0.1"]
        for key in ("SKYSKI_MCSM_GATEWAY_KEY","SKYSKI_MCSM_GATEWAY_HOST","SKYSKI_MCSM_CONSOLE_PORT","SKYSKI_MCSM_SOCKET_ENABLED","SKYSKI_MCSM_FILES_ENABLED","SKYSKI_MCSM_CHUNKS_ENABLED","SKYSKI_MCSM_CHUNK_KEY","NODE_EXTRA_CA_CERTS","NO_PROXY"):
            if key in env:args+=["-e",key+"="+env[key]]
        args+=["-e","HOME=/tmp"]
        if side=="all-in-one":
            args+=["-e","MCSM_SKYSKI_NETWORK=host","--mount",f"type=bind,src={folder},dst=/data"]
        else:
            for name in ("data","logs"):
                args+=["--mount",f"type=bind,src={folder/name},dst=/opt/mcsmanager/{side}/{name}"]
        if env.get("NODE_EXTRA_CA_CERTS"):
            cert=Path(env["NODE_EXTRA_CA_CERTS"])
            args+=["--mount",f"type=bind,src={cert},dst={cert},readonly"]
        for host,target in extra_mounts:
            args+=["--mount",f"type=bind,src={host},dst={target}"]
        args+=["skyskitown/mcsmanager:v10.22.2-skyski" if side=="all-in-one" else "skyskitown/mcsmanager-"+side+":v10.22.2-skyski"]
        self.proc=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
    def poll(self):return self.proc.poll()
    def wait(self,timeout):return self.proc.wait(timeout=timeout)
    def terminate(self):
        if self.poll() is None:
            subprocess.run(["docker","stop","--time","8",self.name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=12,check=False)
    def kill(self):
        subprocess.run(["docker","rm","-f",self.name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,check=False)
        if self.poll() is None:self.proc.kill()

def start_image(side,folder,env,log,extra_mounts=()):
    return DockerProcess(side,folder,env,log,extra_mounts)
