import os
import paramiko
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

host = os.getenv('SPARK_HOST', 'localhost')
port = int(os.getenv('SPARK_PORT', '22'))
username = os.getenv('SPARK_USER', 'hadoop')
password = os.getenv('SPARK_PASSWORD', '')

SCRIPT_MAP = {
    'dashboard': 'spark_dashboard_data.py',
    'recommendation_pro': 'spark_recommendation_pro.py',
    'recommend_pro': 'spark_recommendation_pro.py',
    'als_pro': 'spark_recommendation_pro.py',
}

job_name = sys.argv[1].lower() if len(sys.argv) > 1 else 'dashboard'
script_name = SCRIPT_MAP.get(job_name)
if not script_name:
    print("Usage: python deploy_spark.py [dashboard|recommendation_pro|recommend_pro|als_pro]")
    sys.exit(1)

local_script = os.path.abspath(script_name)
remote_script = f"/home/hadoop/{script_name}"

print(f"Connecting to {host} as {username}...")

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

try:
    ssh.connect(host, port, username, password)

    print(f"Uploading {local_script} to {remote_script}")
    sftp = ssh.open_sftp()
    sftp.put(local_script, remote_script)
    sftp.close()

    print("Executing Spark Job on VM...")
    print("使用集群配置（优化后的均衡配置）:")
    print("     - bd0: 5GB内存, 4核 (Master + Worker)")
    print("     - bd1: 3.5GB内存, 2核 (Worker)")
    print("     - bd2: 3.5GB内存, 2核 (Worker)")
    print("     - 总资源: 7.5GB内存, 6核\n")

    cmd = (
        "source ~/.bash_profile 2>/dev/null || source ~/.bashrc 2>/dev/null; "
        "export PYSPARK_PYTHON=/home/hadoop/anaconda3/bin/python; "
        "export PYSPARK_DRIVER_PYTHON=/home/hadoop/anaconda3/bin/python; "
        f"spark-submit "
        f"--master spark://bd0:7077 "
        f"--driver-memory 2g "
        f"--executor-memory 2000m "
        f"--executor-cores 2 "
        f"--num-executors 3 "
        f"--conf spark.cores.max=6 "
        f"--conf spark.deploy.spreadOut=true "
        f"--conf spark.sql.shuffle.partitions=6 "
        f"--conf spark.default.parallelism=6 "
        f"--conf spark.executor.memoryOverhead=500m "
        f"--conf spark.shuffle.io.maxRetries=10 "
        f"--conf spark.shuffle.io.retryWait=30s "
        f"--conf spark.reducer.maxSizeInFlight=24m "
        f"--jars /home/hadoop/mysql-connector-java-8.0.28.jar {remote_script}"
    )

    stdin, stdout, stderr = ssh.exec_command(cmd, get_pty=True)

    for line in iter(stdout.readline, ""):
        print(line, end="")

    for line in iter(stderr.readline, ""):
        print(line, end="", file=sys.stderr)

    exit_status = stdout.channel.recv_exit_status()
    print(f"\nJob finished with exit status: {exit_status}")

except Exception as e:
    print(f"Error: {e}")
finally:
    ssh.close()
