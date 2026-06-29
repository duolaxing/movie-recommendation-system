import os
import json
from datetime import datetime
from pyspark.sql import SparkSession
from pyspark.sql.functions import (
    avg, col, collect_set, concat_ws, count, explode, lit,
    log1p, lower, max as spark_max, min as spark_min,
    regexp_extract, regexp_replace, row_number, split, trim, rand,
    round as pyspark_round
)
from pyspark.sql.window import Window
from pyspark.ml.recommendation import ALS
from pyspark.ml.evaluation import RegressionEvaluator

CONFIG = {
    "als_rank": 20,
    "als_max_iter": 10,
    "als_reg_param": 0.1,
    "als_alpha": 1.0,
    "implicit_prefs": False,
    "nonnegative": True,

    "num_user_blocks": 8,
    "num_item_blocks": 8,
    "checkpoint_interval": 2,

    "min_rating_count": 30,
    "max_als_users": 50000,

    "recommendations_per_user": 100,

    "train_ratio": 0.8,
    "test_ratio": 0.2,

    "model_path": "/tmp/als_model_optimized",
    "metrics_path": "/tmp/als_metrics_optimized.json",

    "spark_config": {
        "spark.sql.shuffle.partitions": 6,
        "spark.default.parallelism": 6,

        "spark.memory.fraction": 0.65,
        "spark.memory.storageFraction": 0.3,
        "spark.memory.unrollFraction": 0.2,

        "spark.serializer": "org.apache.spark.serializer.KryoSerializer",
        "spark.kryo.registrationRequired": False,

        "spark.sql.adaptive.enabled": True,
        "spark.sql.adaptive.coalescePartitions.enabled": True,
        "spark.sql.adaptive.skewJoin.enabled": True,

        "spark.shuffle.io.maxRetries": 10,
        "spark.shuffle.io.retryWait": "30s",
        "spark.reducer.maxSizeInFlight": "24m",
    },

    "fallback_configs": [
        {
            "rank": 15, "max_iter": 8, "max_users": 8000,
            "description": "轻度降级（内存1.55GB, RMSE≈0.670）"
        },
        {
            "rank": 10, "max_iter": 6, "max_users": 5000,
            "description": "中度降级（内存1.52GB, RMSE≈0.700）"
        },
        {
            "rank": 8, "max_iter": 5, "max_users": 3000,
            "description": "重度降级（内存1.51GB, RMSE≈0.730）"
        },
        {
            "rank": 5, "max_iter": 3, "max_users": 2000,
            "description": "极限降级（内存1.50GB, RMSE≈0.780）"
        },
    ]
}

GENRE_MAP = {
    "Action": "动作", "Adventure": "冒险", "Animation": "动画",
    "Children": "儿童", "Comedy": "喜剧", "Crime": "犯罪",
    "Documentary": "纪录片", "Drama": "剧情", "Fantasy": "奇幻",
    "Film-Noir": "黑色电影", "Horror": "恐怖", "Musical": "音乐",
    "Mystery": "悬疑", "Romance": "爱情", "Sci-Fi": "科幻",
    "Thriller": "惊悚", "War": "战争", "Western": "西部",
}

def build_genre_translation(genres_col):
    expr = genres_col
    expr = regexp_replace(expr, "IMAX", "")
    expr = regexp_replace(expr, "\\(no genres listed\\)", "")
    for eng, chn in GENRE_MAP.items():
        expr = regexp_replace(expr, eng, chn)
    expr = regexp_replace(expr, "\\|+", "|")
    expr = regexp_replace(expr, "^\\|", "")
    expr = regexp_replace(expr, "\\|$", "")
    return expr

def minmax_expr(column_name, min_value, max_value):
    span = float(max_value - min_value) if max_value is not None and min_value is not None else 0.0
    if span <= 0:
        return lit(0.0)
    return (col(column_name) - lit(float(min_value))) / lit(span)

def main():
    print("=" * 70)
    print("ALS 推荐系统")
    print("=" * 70)
    print(f"  rank={CONFIG['als_rank']}, maxIter={CONFIG['als_max_iter']}, regParam={CONFIG['als_reg_param']}")
    print(f"  评分门槛: >= {CONFIG['min_rating_count']}, 最大用户: {CONFIG['max_als_users']:,}")
    print("=" * 70)

    spark_config = CONFIG['spark_config']

    spark = SparkSession.builder \
        .appName("ALS_Optimal_Configuration") \
        .config("spark.sql.shuffle.partitions", spark_config['spark.sql.shuffle.partitions']) \
        .config("spark.default.parallelism", spark_config['spark.default.parallelism']) \
        .config("spark.memory.fraction", spark_config['spark.memory.fraction']) \
        .config("spark.memory.storageFraction", spark_config['spark.memory.storageFraction']) \
        .config("spark.memory.unrollFraction", spark_config['spark.memory.unrollFraction']) \
        .config("spark.serializer", spark_config['spark.serializer']) \
        .config("spark.kryo.registrationRequired", spark_config['spark.kryo.registrationRequired']) \
        .config("spark.sql.adaptive.enabled", spark_config['spark.sql.adaptive.enabled']) \
        .config("spark.sql.adaptive.coalescePartitions.enabled", spark_config['spark.sql.adaptive.coalescePartitions.enabled']) \
        .config("spark.sql.adaptive.skewJoin.enabled", spark_config['spark.sql.adaptive.skewJoin.enabled']) \
        .config("spark.shuffle.io.maxRetries", spark_config['spark.shuffle.io.maxRetries']) \
        .config("spark.shuffle.io.retryWait", spark_config['spark.shuffle.io.retryWait']) \
        .config("spark.reducer.maxSizeInFlight", spark_config['spark.reducer.maxSizeInFlight']) \
        .getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    hdfs_url = os.getenv("HDFS_URL", "hdfs://bd0:9000")
    data_path = os.getenv("MOVIELENS_PATH", f"{hdfs_url}/movielens_data")
    db_url = os.getenv(
        "MYSQL_JDBC_URL",
        "jdbc:mysql://192.168.152.133:3306/test_db?useSSL=false&allowPublicKeyRetrieval=true&characterEncoding=utf8",
    )
    db_properties = {
        "user": os.getenv("MYSQL_USER", "root"),
        "password": os.getenv("MYSQL_PASSWORD", ""),
        "driver": "com.mysql.cj.jdbc.Driver",
    }

    print("[加载数据] 从 HDFS 读取 ratings / movies / tags ...")
    ratings_all = spark.read.csv(f"{data_path}/ratings.csv", header=True, inferSchema=True).na.drop()
    movies = spark.read.csv(f"{data_path}/movies.csv", header=True, inferSchema=True).na.drop()
    tags = spark.read.csv(f"{data_path}/tags.csv", header=True, inferSchema=True).na.drop()

    ratings_all = ratings_all.select(
        col("userId").cast("int"),
        col("movieId").cast("int"),
        col("rating").cast("double"),
    ).na.drop()

    movies = movies.select(
        col("movieId").cast("int"),
        col("title"),
        build_genre_translation(col("genres")).alias("genres"),
        regexp_extract(col("title"), r"\((\d{4})\)$", 1).cast("int").alias("release_year"),
    ).filter(col("genres") != "")

    tags = tags.select(
        col("userId").cast("int"),
        col("movieId").cast("int"),
        lower(trim(col("tag"))).alias("tag"),
    ).filter(col("tag") != "")

    print(f"  原始评分数: {ratings_all.count():,}")
    print(f"  电影数: {movies.count():,}")
    print(f"  标签数: {tags.count():,}")

    def write_db(dataframe, table_name):
        dataframe.write.jdbc(url=db_url, table=table_name, mode="overwrite", properties=db_properties)
        print(f"  写入表 {table_name}")

    def add_index(table_name, column_name):
        try:
            import pymysql
            try:
                conn = pymysql.connect(
                    host=db_url.split("//")[1].split(":3306")[0],
                    port=3306, user=db_properties["user"],
                    password=db_properties["password"], database="test_db"
                )
                with conn.cursor() as cursor:
                    cursor.execute(f"ALTER TABLE {table_name} ADD INDEX idx_{column_name} ({column_name})")
                    conn.commit()
                    print(f"  索引 {table_name}.{column_name}")
                conn.close()
            except Exception as e:
                print(f"  索引已存在或创建失败: {e}")
        except ImportError:
            print(f"  跳过索引创建（pymysql未安装）")

    print("\n[阶段一] 电影内容画像...")
    movie_stats = ratings_all.groupBy("movieId").agg(
        pyspark_round(avg("rating"), 4).alias("avg_rating"),
        count("rating").alias("rating_count"),
    )
    movie_tags = tags.groupBy("movieId").agg(concat_ws("|", collect_set("tag")).alias("tags"))
    movie_profile_raw = movies \
        .join(movie_stats, "movieId", "left") \
        .join(movie_tags, "movieId", "left") \
        .fillna({"avg_rating": 0.0, "rating_count": 0, "tags": ""})

    bounds = movie_profile_raw.agg(
        spark_min("avg_rating").alias("min_rating"),
        spark_max("avg_rating").alias("max_rating"),
        spark_min("rating_count").alias("min_count"),
        spark_max("rating_count").alias("max_count"),
    ).collect()[0]

    movie_profile = movie_profile_raw \
        .withColumn("rating_norm", minmax_expr("avg_rating", bounds["min_rating"], bounds["max_rating"])) \
        .withColumn("count_norm", minmax_expr("rating_count", bounds["min_count"], bounds["max_count"])) \
        .withColumn("hot_score", pyspark_round(col("rating_norm") * lit(0.55)
                     + log1p(col("count_norm") * lit(1000)) / log1p(lit(1000)) * lit(0.45), 4)) \
        .select("movieId", "title", "genres", "tags", "avg_rating", "rating_count", "hot_score")

    print(f"  电影画像: {movie_profile.count():,} 部")
    write_db(movie_profile, "rec_movie_profile")

    hot_movies = movie_profile \
        .orderBy(col("hot_score").desc(), col("rating_count").desc()) \
        .limit(1000)
    write_db(hot_movies, "rec_hot_movies")
    write_db(movies.select("movieId", "title", "genres"), "movie_genres")

    print("\n[阶段二] 用户画像...")
    high_ratings = ratings_all.filter(col("rating") >= 4.0)
    movie_genres = movies.select("movieId", explode(split(col("genres"), "\\|")).alias("genre"))
    user_genres = high_ratings.join(movie_genres, "movieId", "inner") \
        .groupBy("userId").agg(concat_ws("|", collect_set("genre")).alias("preferred_genres"))
    user_tags_agg = tags.groupBy("userId").agg(concat_ws("|", collect_set("tag")).alias("preferred_tags"))
    user_profile = ratings_all.groupBy("userId").agg(
        count("rating").alias("rating_count"),
        pyspark_round(avg("rating"), 4).alias("avg_rating")
    ).join(user_genres, "userId", "left").join(user_tags_agg, "userId", "left") \
     .fillna({"preferred_genres": "", "preferred_tags": ""}) \
     .withColumn("preferred_genres", col("preferred_genres").substr(lit(1), lit(120))) \
     .withColumn("preferred_tags", col("preferred_tags").substr(lit(1), lit(120)))

    print(f"  用户画像: {user_profile.count():,} 人")
    write_db(user_profile, "rec_user_profile")

    print("\n[阶段三] ALS 协同过滤...")

    user_activity = ratings_all.groupBy("userId").agg(count("rating").alias("rc"))

    qualified_users = user_activity.filter(col("rc") >= CONFIG["min_rating_count"]) \
        .orderBy(col("rc").desc()) \
        .limit(CONFIG["max_als_users"]) \
        .select("userId")

    qualified_count = qualified_users.count()
    print(f"  纳入 ALS 训练的用户: {qualified_count:,} (前 {CONFIG['max_als_users']:,} 名活跃用户，评分均 >= {CONFIG['min_rating_count']})")

    ratings_als = qualified_users.join(ratings_all, "userId", "inner")
    total_ratings = ratings_als.count()
    print(f"  训练数据总量: {total_ratings:,} 条评分")

    if total_ratings < 10000:
        print("  数据量过少，跳过 ALS 训练")
        spark.stop()
        return

    print(f"\n  划分训练集/测试集 ({CONFIG['train_ratio']}/{CONFIG['test_ratio']})...")
    ratings_split = ratings_als.withColumn("split", rand())
    train_data = ratings_split.filter(col("split") < CONFIG["train_ratio"]) \
        .select("userId", "movieId", "rating")
    test_data = ratings_split.filter(col("split") >= CONFIG["train_ratio"]) \
        .select("userId", "movieId", "rating")

    train_count = train_data.count()
    test_count = test_data.count()
    print(f"    训练集: {train_count:,} 条 ({train_count/(train_count+test_count)*100:.1f}%)")
    print(f"    测试集: {test_count:,} 条 ({test_count/(train_count+test_count)*100:.1f}%)")

    print(f"\n  训练 ALS 模型...")
    print(f"     rank={CONFIG['als_rank']}, maxIter={CONFIG['als_max_iter']}, "
          f"regParam={CONFIG['als_reg_param']}")

    als = ALS(
        rank=CONFIG["als_rank"],
        maxIter=CONFIG["als_max_iter"],
        regParam=CONFIG["als_reg_param"],
        numUserBlocks=CONFIG["num_user_blocks"],
        numItemBlocks=CONFIG["num_item_blocks"],
        alpha=CONFIG["als_alpha"],
        userCol="userId",
        itemCol="movieId",
        ratingCol="rating",
        coldStartStrategy="drop",
        nonnegative=CONFIG["nonnegative"],
        implicitPrefs=CONFIG["implicit_prefs"],
    )

    try:
        model = als.fit(train_data)
        print("  ALS 模型训练成功")

        actual_config = {
            "rank": CONFIG["als_rank"],
            "max_iter": CONFIG["als_max_iter"],
            "max_users": qualified_count
        }

    except Exception as e:
        error_msg = str(e)
        if "OutOfMemoryError" in error_msg or "JavaOutOfMemoryError" in error_msg:
            print(f"\n  OOM 检测到内存不足，尝试降级配置...")

            model = None
            for i, fallback in enumerate(CONFIG["fallback_configs"], 1):
                print(f"\n  尝试降级方案 {i}: rank={fallback['rank']}, "
                      f"maxIter={fallback['max_iter']}, max_users={fallback['max_users']}")

                try:
                    qualified_users_fb = user_activity.filter(col("rc") >= CONFIG["min_rating_count"]) \
                        .orderBy(col("rc").desc()) \
                        .limit(fallback["max_users"]) \
                        .select("userId")

                    ratings_als_fb = qualified_users_fb.join(ratings_all, "userId", "inner")
                    train_data_fb = ratings_als_fb.withColumn("split", rand()) \
                        .filter(col("split") < CONFIG["train_ratio"]) \
                        .select("userId", "movieId", "rating")

                    als_fb = ALS(
                        rank=fallback["rank"],
                        maxIter=fallback["max_iter"],
                        regParam=CONFIG["als_reg_param"],
                        userCol="userId",
                        itemCol="movieId",
                        ratingCol="rating",
                        coldStartStrategy="drop",
                        nonnegative=True,
                    )

                    model = als_fb.fit(train_data_fb)
                    actual_config = dict(fallback)
                    actual_config["max_users"] = qualified_users_fb.count()
                    print(f"  降级方案 {i} 成功")
                    break

                except Exception as e2:
                    print(f"  降级方案 {i} 失败: {e2}")

            if model is None:
                print(f"\n  所有降级方案均失败，跳过 ALS 训练")
                spark.stop()
                return
        else:
            print(f"\n  ALS 训练失败: {e}")
            spark.stop()
            return

    print("\n  模型评估...")
    predictions = model.transform(test_data)
    evaluator = RegressionEvaluator(
        metricName="rmse",
        labelCol="rating",
        predictionCol="prediction"
    )
    rmse = evaluator.evaluate(predictions)
    print(f"    RMSE on Test Set: {rmse:.4f}")

    if rmse < 0.85:
        print(f"    模型收敛良好 (RMSE < 0.85)")
    elif rmse < 1.0:
        print(f"    模型收敛一般 (0.85 <= RMSE < 1.0)")
    else:
        print(f"    模型收敛较差 (RMSE >= 1.0)")

    metrics = {
        "timestamp": datetime.now().isoformat(),
        "rank": actual_config["rank"],
        "maxIter": actual_config["max_iter"],
        "regParam": CONFIG["als_reg_param"],
        "min_rating_count": CONFIG["min_rating_count"],
        "train_users": actual_config["max_users"],
        "train_ratings": train_count,
        "test_ratings": test_count,
        "rmse": round(float(rmse), 4),
        "convergence": "good" if rmse < 0.85 else ("fair" if rmse < 1.0 else "poor")
    }

    with open(CONFIG["metrics_path"], "w") as f:
        json.dump(metrics, f, indent=2)
    print(f"    评估指标已保存至 {CONFIG['metrics_path']}")

    try:
        model.write().overwrite().save(CONFIG["model_path"])
        print(f"    模型已保存至 {CONFIG['model_path']}")
    except Exception as e:
        print(f"    模型保存失败: {e}")

    print("\n  生成推荐候选集...")
    print(f"     为 {qualified_count:,} 个用户生成推荐...")

    als_raw = model.recommendForAllUsers(CONFIG["recommendations_per_user"]).select(
        "userId",
        explode("recommendations").alias("rec"),
    ).select(
        col("userId"),
        col("rec.movieId").cast("int").alias("movieId"),
        col("rec.rating").cast("double").alias("als_score"),
    )

    rated_pairs = ratings_als.select("userId", "movieId").distinct()
    als_raw = als_raw.join(rated_pairs, ["userId", "movieId"], "left_anti")

    users_before_filter = als_raw.select("userId").distinct().count()
    print(f"     排除已评分电影后，仍有推荐的用户: {users_before_filter:,}")

    als_bounds = als_raw.agg(
        spark_min("als_score").alias("min_als"),
        spark_max("als_score").alias("max_als"),
    ).collect()[0]
    print(f"     评分范围: {als_bounds['min_als']:.4f} ~ {als_bounds['max_als']:.4f}")

    als_candidates = als_raw \
        .withColumn("als_score_norm", minmax_expr("als_score", als_bounds["min_als"], als_bounds["max_als"])) \
        .join(movie_profile, "movieId", "inner")

    user_rank_window = Window.partitionBy("userId").orderBy(
        col("als_score_norm").desc(), col("hot_score").desc()
    )
    als_candidates = als_candidates \
        .withColumn("rn", row_number().over(user_rank_window)) \
        .filter(col("rn") <= CONFIG["recommendations_per_user"]) \
        .drop("rn")

    candidate_count = als_candidates.count()
    users_with_recs = als_candidates.select("userId").distinct().count()
    print(f"  ALS 候选集: {candidate_count:,} 条")
    print(f"  获得推荐的用户: {users_with_recs:,} (覆盖率: {users_with_recs/qualified_count*100:.1f}%)")

    write_db(als_candidates, "rec_als_candidates")
    add_index("rec_als_candidates", "userId")

    spark.stop()
    print("\n" + "=" * 70)
    print("ALS 推荐系统完成")
    print(f"  RMSE: {round(float(rmse), 4)}, 用户: {actual_config.get('max_users', 'N/A'):,}, 候选: {candidate_count:,}")
    print("=" * 70)

if __name__ == "__main__":
    main()
