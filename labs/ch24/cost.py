"""Chapter 24: what the laptop stack costs. No money, but memory, CPU and disk.

    python labs/ch24/cost.py          (make cost)

Measures, at this moment:
  1. each of the stack's Docker containers (docker stats): the kind node holds the whole cluster;
  2. inside the node, each Kubernetes namespace (crictl stats, the container runtime's own figures);
  3. what the pods have asked the scheduler for (requests), against what the node can give: this, not what they
     use, decides whether the next pipeline step starts or waits in Pending;
  4. disk: the images on the node and the database volume.
Needs only docker on your laptop (the node's own kubectl and crictl do the rest).
"""
import json
import subprocess
from collections import defaultdict

NODE = "gift-kfp-control-plane"
STACK = ("gift-kfp-control-plane", "gift-postgres", "kfp-anywhere-runner")


def sh(*cmd: str) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def mib(n: float) -> str:
    return f"{n / 2**20:,.0f} MiB"


info = json.loads(sh("docker", "info", "--format", "{{json .}}"))
print(f"Docker: {info['NCPU']} CPUs, {mib(info['MemTotal'])} of memory for all containers")

print("\n1. The stack's containers (docker stats)")
total = 0.0
for line in sh("docker", "stats", "--no-stream", "--format", "{{json .}}").splitlines():
    s = json.loads(line)
    if s["Name"] in STACK:
        used = s["MemUsage"].split(" / ")[0]
        num, unit = float(used[:-3]), used[-3:]
        total += num * {"KiB": 2**10, "MiB": 2**20, "GiB": 2**30}[unit]
        print(f"   {s['Name']:<26} memory {used:>10}   CPU {s['CPUPerc']:>7}")
print(f"   {'all three':<26} memory {mib(total):>10}   ({total / info['MemTotal']:.0%} of Docker's memory)")

print("\n2. Inside the node, by namespace (crictl stats: memory in use, CPU now)")
stats = json.loads(sh("docker", "exec", NODE, "crictl", "stats", "-o", "json"))["stats"]
mem, cpu, count = defaultdict(float), defaultdict(float), defaultdict(int)
for s in stats:
    ns = s["attributes"]["labels"]["io.kubernetes.pod.namespace"]
    if "memory" in s:
        mem[ns] += float(s["memory"].get("workingSetBytes", {}).get("value", 0))
        cpu[ns] += float(s.get("cpu", {}).get("usageNanoCores", {}).get("value", 0)) / 1e9
        count[ns] += 1
for ns in sorted(mem, key=lambda n: -mem[n]):
    print(f"   {ns:<20} {count[ns]:>3} containers   memory {mib(mem[ns]):>10}   CPU {cpu[ns]:.2f} cores")
print(f"   {'all':<20} {sum(count.values()):>3} containers   memory {mib(sum(mem.values())):>10}   "
      f"CPU {sum(cpu.values()):.2f} cores")

print("\n3. What the pods have asked for (requests), against what the node can give")
kc = ["docker", "exec", NODE, "kubectl", "--kubeconfig", "/etc/kubernetes/admin.conf"]
desc = sh(*kc, "describe", "node", NODE)
alloc = desc.split("Allocatable:")[1].split("System Info:")[0]
print("   allocatable: " + ", ".join(" ".join(line.split()) for line in alloc.splitlines()
                                     if line.strip().startswith(("cpu", "memory"))))
part = desc.split("Allocated resources:")[1].split("Events:")[0]
for line in part.splitlines():
    if line.strip().startswith(("cpu", "memory")):
        name, req, req_pct, lim, lim_pct = line.split()
        print(f"   {name:<12} requests {req} {req_pct}, limits {lim} {lim_pct}")

print("\n4. Disk")
images = sh("docker", "exec", NODE, "crictl", "imagefsinfo", "-o", "json")
used = json.loads(images)["status"]["imageFilesystems"][0]["usedBytes"]["value"]
print(f"   images on the node: {int(used) / 2**30:.1f} GiB")
for line in sh("docker", "system", "df", "-v", "--format", "{{json .Volumes}}").splitlines():
    for v in json.loads(line):
        if v["Name"] == "kfp-anywhere_gift-pgdata":
            print(f"   database volume {v['Name']}: {v['Size']}")
