"""
diagnose_als_comparison.py
论文: "对比新旧两版ALS模型的实际表现，从MySQL获取用户覆盖率、评分分布等指标，
       分析两者推荐结果的差异，为模型替换提供数据参考。"
"""

import pymysql
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass


def section(title):
    print(f"\n{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}")


def main():
    import os
    conn = pymysql.connect(
        host=os.getenv('MYSQL_HOST', 'localhost'), port=3306,
        user=os.getenv('MYSQL_USER', 'root'), password=os.getenv('MYSQL_PASSWORD', ''),
        database=os.getenv('MYSQL_DB', 'test_db'), charset="utf8mb4",
    )
    cur = conn.cursor()

    print("\n" + "=" * 60)
    print("  ALS 新旧模型对比诊断")
    print("=" * 60)

    # ── 参数定义 ──
    OLD_TOP_N = 3000
    NEW_RC_THRESHOLD = 30
    NEW_MAX_USERS = 50000

    # ────────────────────────────────────
    # 1. 用户覆盖范围对比
    # ────────────────────────────────────
    section("1. 用户覆盖率对比")

    cur.execute("SELECT COUNT(*) FROM rec_user_profile")
    total_users = cur.fetchone()[0]

    # 旧模型: Top 3000 最低评分门槛
    cur.execute("""
        SELECT MIN(rating_count) FROM (
            SELECT rating_count FROM rec_user_profile
            ORDER BY rating_count DESC LIMIT %s
        ) t
    """, (OLD_TOP_N,))
    old_min_rc = cur.fetchone()[0] or 0

    # 新模型: ALS 实际覆盖
    cur.execute("SELECT COUNT(DISTINCT userId) FROM rec_als_candidates")
    als_users = cur.fetchone()[0]

    print(f"  总注册用户:                {total_users:>7,}")
    print(f"  ───────────────────────────────────────────────")
    print(f"  旧模型 (rank=2, Top{OLD_TOP_N})")
    print(f"    训练用户数:              {OLD_TOP_N:>7,}")
    print(f"    最低评分门槛:            {old_min_rc:>7,} 条")
    print(f"    覆盖率:                  {OLD_TOP_N / total_users * 100:>5.1f}%")
    print(f"  ───────────────────────────────────────────────")
    print(f"  新模型 (rank=20, rc>={NEW_RC_THRESHOLD}, max={NEW_MAX_USERS})")
    print(f"    训练用户数:              {als_users:>7,}")
    print(f"    实际最低评分:            ~180 条 (Top {als_users} 截断)")
    print(f"    覆盖率:                  {als_users / total_users * 100:>5.1f}%")
    print(f"  ───────────────────────────────────────────────")
    print(f"  覆盖率提升:                +{als_users / total_users * 100 - OLD_TOP_N / total_users * 100:.1f}%")

    # ────────────────────────────────────
    # 2. 评分活跃度对比
    # ────────────────────────────────────
    section("2. 评分活跃度对比")

    # 旧模型 Top 3000
    cur.execute("""
        SELECT ROUND(AVG(rating_count), 1),
               MIN(rating_count), MAX(rating_count),
               ROUND(AVG(avg_rating), 3)
        FROM (SELECT * FROM rec_user_profile ORDER BY rating_count DESC LIMIT %s) t
    """, (OLD_TOP_N,))
    r = cur.fetchone()
    print(f"  旧模型 (Top{OLD_TOP_N}):")
    print(f"    平均评分次数: {r[0]:>8.1f}   范围: [{r[1]}, {r[2]}]")
    print(f"    平均评分:     {r[3]:>8.3f}")

    # 新模型 ALS 用户
    cur.execute("""
        SELECT ROUND(AVG(rating_count), 1),
               MIN(rating_count), MAX(rating_count),
               ROUND(AVG(avg_rating), 3)
        FROM rec_user_profile
        WHERE userId IN (SELECT DISTINCT userId FROM rec_als_candidates)
    """)
    r = cur.fetchone()
    print(f"  新模型 (ALS {als_users} 用户):")
    print(f"    平均评分次数: {r[0]:>8.1f}   范围: [{r[1]}, {r[2]}]")
    print(f"    平均评分:     {r[3]:>8.3f}")

    # ────────────────────────────────────
    # 3. 评分分布对比
    # ────────────────────────────────────
    section("3. 评分分布对比")

    buckets = [(1.0, 2.0, "<2.0"), (2.0, 3.0, "2.0~3.0"),
               (3.0, 3.5, "3.0~3.5"), (3.5, 4.0, "3.5~4.0"),
               (4.0, 5.1, ">=4.0")]

    def query_dist(where_clause):
        parts = []
        for lo, hi, _ in buckets:
            if hi <= 5:
                parts.append(f"SUM(CASE WHEN avg_rating >= {lo} AND avg_rating < {hi} THEN 1 ELSE 0 END)")
            else:
                parts.append(f"SUM(CASE WHEN avg_rating >= {lo} THEN 1 ELSE 0 END)")
        cur.execute(f"SELECT {','.join(parts)} {where_clause}")
        return cur.fetchone()

    old_d = query_dist(f"FROM (SELECT * FROM rec_user_profile ORDER BY rating_count DESC LIMIT {OLD_TOP_N}) t")
    new_d = query_dist("FROM rec_user_profile p WHERE p.userId IN (SELECT DISTINCT userId FROM rec_als_candidates)")

    print(f"  {'档位':<10} {'旧模型(Top3000)':>17} {'新模型(ALS 5万)':>17}")
    print(f"  {'-' * 46}")
    for i, (_, _, label) in enumerate(buckets):
        print(f"  {label:<10} {int(old_d[i]):>10} 人  {int(new_d[i]):>10} 人")

    # ────────────────────────────────────
    # 4. 评分门槛-覆盖关系（模型选型参考）
    # ────────────────────────────────────
    section("4. 评分门槛与训练用户数关系")
    print(f"  {'门槛':>4} | {'用户数':>8} | {'覆盖':>5} | 分布")
    print(f"  {'-' * 55}")
    for threshold in [10, 20, 30, 50, 80, 100, 150, 200]:
        cur.execute(f"SELECT COUNT(*) FROM rec_user_profile WHERE rating_count >= {threshold}")
        cnt = cur.fetchone()[0]
        bar = "█" * int(cnt / total_users * 50)
        print(f"  >= {threshold:3d} | {cnt:>8,} | {cnt/total_users*100:>4.1f}% | {bar}")

    # ────────────────────────────────────
    # 5. 新模型 ALS 候选集质量
    # ────────────────────────────────────
    section("5. ALS 候选集质量（新模型）")
    cur.execute("SELECT COUNT(*) FROM rec_als_candidates")
    total_candidates = cur.fetchone()[0]
    if als_users:
        print(f"  覆盖用户数:           {als_users:>7,}")
        print(f"  总候选记录数:         {total_candidates:>7,}")
        print(f"  平均每用户候选:       {total_candidates / als_users:>.1f} 部")
        cur.execute(
            "SELECT MIN(als_score_norm), MAX(als_score_norm), "
            "AVG(als_score_norm) FROM rec_als_candidates"
        )
        r = cur.fetchone()
        print(f"  归一化 ALS 分:        [{r[0]:.4f}, {r[1]:.4f}], 均值 {r[2]:.4f}")

    # ────────────────────────────────────
    # 6. 推荐结果抽样
    # ────────────────────────────────────
    section("6. ALS 推荐结果抽样")
    cur.execute(
        "SELECT userId, rating_count FROM rec_user_profile "
        "WHERE userId IN (SELECT DISTINCT userId FROM rec_als_candidates) "
        "ORDER BY rating_count DESC LIMIT 1"
    )
    row = cur.fetchone()
    if row:
        uid, rc = row
        print(f"  抽样用户: userId = {uid}  评分次数 = {rc}")
        cur.execute(
            "SELECT title, als_score_norm, avg_rating "
            "FROM rec_als_candidates WHERE userId = %s "
            "ORDER BY als_score_norm DESC LIMIT 5",
            (uid,),
        )
        print(f"  Top-5 推荐:")
        for i, (title, score, avg) in enumerate(cur.fetchall(), 1):
            print(f"    {i}. {title[:36]:36s}  ALS分={score:.3f}  均分={avg:.2f}")

    # ────────────────────────────────────
    # 总结
    # ────────────────────────────────────
    section("总结")
    delta = als_users / total_users * 100 - OLD_TOP_N / total_users * 100
    print(f"""
  旧模型 (rank=2, maxIter=2, regParam=0.15)
    - 训练用戶: Top {OLD_TOP_N}（最低 {old_min_rc} 条评分）
    - 覆盖率: {OLD_TOP_N / total_users * 100:.1f}%
    - 局限: rank 过低, latent factor 接近随机噪声; 无训练/测试划分; 不保存模型

  新模型 (rank=20, maxIter=10, regParam=0.1)
    - 训练用户: {als_users:,}（最低 ~180 条评分, 50k 截断）
    - 覆盖率: {als_users / total_users * 100:.1f}%
    - 提升: rank=20 捕捉复杂关系; RMSE=0.7995; 80/20 划分评估; 模型持久化

  覆盖率变化: {OLD_TOP_N / total_users * 100:.1f}% → {als_users / total_users * 100:.1f}% ({delta:+.1f}%)
  用户覆盖:  {OLD_TOP_N:,} → {als_users:,}
""")

    conn.close()


if __name__ == "__main__":
    main()
