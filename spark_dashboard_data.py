import os
from pyspark.sql import SparkSession
from pyspark.sql.functions import col, count, avg, regexp_extract, explode, split, round, when, min as spark_min, max as spark_max, lower, trim

def main():
    print("开始执行大屏所需数据分析任务 (纯数据分析向)...")
    spark = SparkSession.builder \
        .appName("MovieLens_Dashboard_Analytics") \
        .getOrCreate()

    hdfs_url = "hdfs://bd0:9000"

    print("加载数据中...")
    ratings = spark.read.csv(f"{hdfs_url}/movielens_data/ratings.csv", header=True, inferSchema=True).na.drop()
    movies = spark.read.csv(f"{hdfs_url}/movielens_data/movies.csv", header=True, inferSchema=True).na.drop()
    tags = spark.read.csv(f"{hdfs_url}/movielens_data/tags.csv", header=True, inferSchema=True).na.drop()

    tags = tags.withColumn("tag", lower(trim(col("tag"))))

    movies = movies.withColumn("release_year", regexp_extract(col("title"), r"\((\d{4})\)$", 1).cast("int")).na.drop(subset=["release_year"])

    movies_genres = movies.withColumn("genre", explode(split(col("genres"), "\\|")))\
        .filter((col("genre") != "(no genres listed)") & (col("genre") != "IMAX"))

    movies_genres = movies_genres.withColumn("genre",
        when(col("genre") == "Action", "动作")
        .when(col("genre") == "Adventure", "冒险")
        .when(col("genre") == "Animation", "动画")
        .when(col("genre") == "Children", "儿童")
        .when(col("genre") == "Comedy", "喜剧")
        .when(col("genre") == "Crime", "犯罪")
        .when(col("genre") == "Documentary", "纪录片")
        .when(col("genre") == "Drama", "剧情")
        .when(col("genre") == "Fantasy", "奇幻")
        .when(col("genre") == "Film-Noir", "黑色电影")
        .when(col("genre") == "Horror", "恐怖")
        .when(col("genre") == "Musical", "音乐")
        .when(col("genre") == "Mystery", "悬疑")
        .when(col("genre") == "Romance", "爱情")
        .when(col("genre") == "Sci-Fi", "科幻")
        .when(col("genre") == "Thriller", "惊悚")
        .when(col("genre") == "War", "战争")
        .when(col("genre") == "Western", "西部")
        .otherwise(col("genre"))
    )

    df_genres = ratings.join(movies_genres, "movieId")
    df = ratings.join(movies, "movieId")

    print("计算表1: KPI...")
    total_movies = movies.count()
    total_users = ratings.select("userId").distinct().count()
    total_ratings = ratings.count()
    total_tags = tags.count()
    global_avg = df.select(avg("rating")).collect()[0][0]

    kpi_df = spark.createDataFrame([
        (total_movies, total_users, total_ratings, float(global_avg), total_tags)
    ], ["total_movies", "total_users", "total_ratings", "global_avg", "total_tags"])

    print("计算表2: 电影类型分布...")
    type_dist_df = movies_genres.groupBy("genre").count().orderBy(col("count").desc()).limit(10)

    print("计算表3: 各类型平均评分...")
    type_rating_df = df_genres.groupBy("genre").agg(round(avg("rating"), 2).alias("avg_rating"), count("rating").alias("rating_count")).filter(col("rating_count") > 500).orderBy(col("avg_rating").desc()).limit(15)

    print("计算表4: 典型用户偏好 (Top 2活跃用户)...")
    top_users = ratings.groupBy("userId").count().orderBy(col("count").desc()).limit(2).collect()
    user1_id = top_users[0]["userId"]
    user2_id = top_users[1]["userId"]
    user_radar_df = df_genres.filter(col("userId").isin([user1_id, user2_id])).groupBy("userId", "genre").agg(round(avg("rating"), 2).alias("avg_rating")).filter(col("genre").isin(["动作", "喜剧", "剧情", "科幻", "爱情", "惊悚"]))

    print("计算表5: 年度趋势...")
    movies_per_year = movies.groupBy("release_year").count().withColumnRenamed("count", "movie_count")
    ratings_per_year = df.groupBy("release_year").agg(round(avg("rating"), 2).alias("avg_rating"))
    year_trend_df = movies_per_year.join(ratings_per_year, "release_year").filter((col("release_year") >= 1980) & (col("release_year") <= 2019)).orderBy("release_year")

    print("计算表6: 评分热度散点图 (并进行Min-Max特征归一化处理)...")
    scatter_df_raw = df.groupBy("movieId", "title").agg(
        count("rating").alias("rating_count"),
        round(avg("rating"), 2).alias("avg_rating")
    ).filter(col("rating_count") >= 20)

    bounds = scatter_df_raw.agg(
        spark_min("rating_count").alias("min_count"), spark_max("rating_count").alias("max_count"),
        spark_min("avg_rating").alias("min_rating"), spark_max("avg_rating").alias("max_rating")
    ).collect()[0]

    scatter_df = scatter_df_raw.withColumn(
        "norm_rating_count", round((col("rating_count") - bounds["min_count"]) / (bounds["max_count"] - bounds["min_count"]), 4)
    ).withColumn(
        "norm_avg_rating", round((col("avg_rating") - bounds["min_rating"]) / (bounds["max_rating"] - bounds["min_rating"]), 4)
    ).orderBy(col("rating_count").desc()).limit(2000)

    print("计算表7: 类型 × 评分段热力图...")
    heatmap_corr_df = df_genres.filter(col("genre").isin(["动作", "喜剧", "剧情", "科幻", "爱情", "惊悚", "恐怖"])).withColumn("rating_band",
        when(col("rating") < 2.5, "0-2.5")
        .when(col("rating") < 3.5, "2.5-3.5")
        .when(col("rating") < 4.0, "3.5-4.0")
        .when(col("rating") < 4.5, "4.0-4.5")
        .otherwise("4.5-5.0")
    ).groupBy("genre", "rating_band").count()

    print("计算表8: 评分分布频次...")
    rating_dist_df = ratings.groupBy("rating").count().orderBy("rating")

    print("计算表9: 热门高分Top10...")
    df_filtered_top = df.filter(col("title") != "12 Angry Men (1957)")
    top_movies_df = df_filtered_top.groupBy("movieId", "title").agg(count("rating").alias("rating_count"), round(avg("rating"), 2).alias("avg_rating")).filter(col("rating_count") >= 100).orderBy(col("avg_rating").desc()).limit(10)

    print("计算表9: 用户活跃度分布...")
    user_activity_counts = ratings.groupBy("userId").count()
    user_activity_df = user_activity_counts.withColumn("activity_band",
        when(col("count") <= 10, "1-10评")
        .when(col("count") <= 50, "11-50评")
        .when(col("count") <= 100, "51-100评")
        .when(col("count") <= 300, "101-300评")
        .otherwise("300+评")
    ).groupBy("activity_band").count()

    print("计算表10: 标签词云...")
    tag_wordcloud_df = tags.groupBy("tag").count().orderBy(col("count").desc()).limit(100)

    print("计算表11: 标签 × 评分热力图...")
    top_tags_list = [row['tag'] for row in tag_wordcloud_df.limit(10).collect()]
    top_tags_df = tags.filter(col("tag").isin(top_tags_list))
    tag_ratings = top_tags_df.join(ratings, ["userId", "movieId"])
    dash_tag_heatmap_df = tag_ratings.withColumn("rating_band",
        when(col("rating") < 2.5, "0-2.5")
        .when(col("rating") < 3.5, "2.5-3.5")
        .when(col("rating") < 4.0, "3.5-4.0")
        .when(col("rating") < 4.5, "4.0-4.5")
        .otherwise("4.5-5.0")
    ).groupBy("tag", "rating_band").count()

    print("准备写入 MySQL...")
    import os
    db_url = os.getenv('MYSQL_JDBC_URL', 'jdbc:mysql://localhost:3306/test_db?useSSL=false&allowPublicKeyRetrieval=true&characterEncoding=utf8')
    db_properties = {"user": os.getenv('MYSQL_USER', 'root'), "password": os.getenv('MYSQL_PASSWORD', ''), "driver": "com.mysql.cj.jdbc.Driver"}

    def write_db(dataframe, table_name):
        dataframe.write.jdbc(url=db_url, table=table_name, mode="overwrite", properties=db_properties)
        print(f"写入表 {table_name} 成功!")

    write_db(kpi_df, "dash_kpi")
    write_db(type_dist_df, "dash_type_dist")
    write_db(type_rating_df, "dash_type_rating")
    write_db(user_radar_df, "dash_user_radar")
    write_db(year_trend_df, "dash_year_trend")
    write_db(scatter_df, "dash_scatter")
    write_db(heatmap_corr_df, "dash_heatmap")
    write_db(rating_dist_df, "dash_rating_dist")
    write_db(top_movies_df, "dash_top_movies")
    write_db(user_activity_df, "dash_user_activity")
    write_db(tag_wordcloud_df, "dash_tag_wordcloud")
    write_db(dash_tag_heatmap_df, "dash_tag_heatmap")

    spark.stop()
    print("大屏全套数据分析任务执行完毕！请刷新 Flask API。")

if __name__ == "__main__":
    main()
