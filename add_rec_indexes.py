"""
给推荐系统核心表批量添加索引
"""

import pymysql

MYSQL_HOST = "192.168.152.133"
MYSQL_USER = "root"
MYSQL_PASSWORD = "123"
MYSQL_DB = "test_db"


def add_simple_index(cur, table, column, index_name=None):
    if index_name is None:
        index_name = f"idx_{column}"
    cur.execute(
        "SELECT COUNT(*) AS cnt FROM information_schema.statistics "
        "WHERE table_schema=%s AND table_name=%s AND index_name=%s",
        (MYSQL_DB, table, index_name),
    )
    if cur.fetchone()["cnt"] > 0:
        print(f"  {table}.{index_name} 已存在，跳过")
        return
    cur.execute(f"ALTER TABLE {table} ADD INDEX {index_name} ({column})")
    print(f"  创建 {table}.{index_name}({column}) 成功")


def main():
    conn = pymysql.connect(
        host=MYSQL_HOST, user=MYSQL_USER, password=MYSQL_PASSWORD,
        database=MYSQL_DB, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )

    with conn.cursor() as cur:
        print("为推荐系统表添加索引...\n")

        # 单列索引
        add_simple_index(cur, "rec_movie_profile", "hot_score")
        add_simple_index(cur, "rec_hot_movies", "hot_score")
        add_simple_index(cur, "rec_user_profile", "rating_count")

        # rec_als_candidates: 复合索引
        index_name = "idx_als_userId"
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM information_schema.statistics "
            "WHERE table_schema=%s AND table_name=%s AND index_name=%s",
            (MYSQL_DB, "rec_als_candidates", index_name),
        )
        if cur.fetchone()["cnt"] > 0:
            print(f"  rec_als_candidates.{index_name} 已存在，跳过")
        else:
            cur.execute(
                f"ALTER TABLE rec_als_candidates "
                f"ADD INDEX {index_name} (userId, als_score_norm DESC, als_score DESC)"
            )
            print(f"  创建 rec_als_candidates.{index_name}(userId, als_score_norm DESC, als_score DESC)")

        conn.commit()
        print("\n索引添加完成")

    conn.close()


if __name__ == "__main__":
    main()
