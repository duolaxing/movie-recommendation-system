import paramiko
import time
import os

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

SPARK_HOME = "/home/hadoop/program/spark-3.0"

try:
    ssh.connect(
        os.getenv('SPARK_HOST', 'localhost'),
        username=os.getenv('SPARK_USER', 'hadoop'),
        password=os.getenv('SPARK_PASSWORD', ''),
    )

    print("=" * 70)
    print("一键重启 HDFS + Spark 集群")
    print("=" * 70)

    print("\nStep 1: 停止 Spark 集群...")
    cmd1 = f"ssh bd0 'source ~/.bash_profile 2>/dev/null; {SPARK_HOME}/sbin/stop-all.sh'"
    stdin, stdout, stderr = ssh.exec_command(cmd1)
    stdout.channel.recv_exit_status()
    print("  Spark 已停止")
    time.sleep(2)

    print("\nStep 2: 停止 HDFS...")
    cmd2 = "ssh bd0 'source ~/.bash_profile 2>/dev/null; stop-all.sh'"
    stdin, stdout, stderr = ssh.exec_command(cmd2)
    stdout.channel.recv_exit_status()
    print("  HDFS 已停止")
    time.sleep(3)

    print("\nStep 3: 启动 HDFS...")
    cmd3 = "ssh bd0 'source ~/.bash_profile 2>/dev/null; start-all.sh'"
    stdin, stdout, stderr = ssh.exec_command(cmd3)
    stdout.channel.recv_exit_status()
    print("  HDFS 已启动")
    time.sleep(5)

    print("\nStep 4: 启动 Spark...")
    cmd4 = f"ssh bd0 'source ~/.bash_profile 2>/dev/null; cd {SPARK_HOME}/sbin && ./start-all.sh'"
    stdin, stdout, stderr = ssh.exec_command(cmd4)
    stdout.channel.recv_exit_status()
    print("  Spark 已启动")
    time.sleep(5)

    print("\nStep 5: 验证 Worker 资源...")
    cmd5 = f"ssh bd0 'cat {SPARK_HOME}/logs/spark-hadoop-org.apache.spark.deploy.master.Master-*.out 2>/dev/null | grep \"Registering worker\" | tail -3'"
    stdin, stdout, stderr = ssh.exec_command(cmd5)
    output = stdout.read().decode()

    print("\nWorker 注册信息:")
    if output.strip():
        for line in output.strip().split('\n'):
            print(f"  {line}")
    else:
        print("  未找到注册信息，等待 10 秒后重试...")
        time.sleep(10)
        stdin2, stdout2, stderr2 = ssh.exec_command(cmd5)
        output2 = stdout2.read().decode()
        for line in output2.strip().split('\n'):
            print(f"  {line}")

    print("\n" + "=" * 70)
    print("HDFS + Spark 集群重启完成！")
    print("=" * 70)
    print("\n现在可以运行 ALS 训练:")
    print("  python spark_recommendation_pro.py")

except Exception as e:
    print(f"错误: {e}")
finally:
    ssh.close()
