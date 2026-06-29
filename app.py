from flask import Flask, jsonify, render_template, request
from flask_cors import CORS
import pymysql
import sys
import os
import math
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed


try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

app = Flask(__name__)
app.jinja_env.auto_reload = True

CORS(app)

app.config['JSON_AS_ASCII'] = False

print("Flask 后端服务启动中...")
print("可视化大屏: http://127.0.0.1:5000/dashboard")
print("个性化推荐: http://127.0.0.1:5000/recommend")
print("==========================================")


_TABLE_CACHE = {}

def table_exists(table_name):
    if table_name not in _TABLE_CACHE:
        row = query_db(
            "SELECT COUNT(*) AS cnt FROM information_schema.tables WHERE table_schema=%s AND table_name=%s",
            (MYSQL_DB, table_name),
            one=True
        )
        _TABLE_CACHE[table_name] = bool(row and row.get("cnt", 0) > 0)
    return _TABLE_CACHE[table_name]


class QueryCache:
    def __init__(self, max_size=50, ttl=300):
        self.cache = OrderedDict()
        self.max_size = max_size
        self.ttl = ttl

    def get(self, key):
        if key in self.cache:
            result, timestamp = self.cache[key]
            if time.time() - timestamp < self.ttl:
                self.cache.move_to_end(key)
                return result
            else:
                del self.cache[key]
        return None

    def set(self, key, value):
        if key in self.cache:
            self.cache.move_to_end(key)
        self.cache[key] = (value, time.time())
        if len(self.cache) > self.max_size:
            self.cache.popitem(last=False)

    def clear(self):
        self.cache.clear()

_recommend_query_cache = QueryCache(max_size=200, ttl=600)

_MOVIE_PROFILE_ALL = None
_MOVIE_PROFILE_LOADED = False

def _load_movie_profile_cache():
    global _MOVIE_PROFILE_ALL, _MOVIE_PROFILE_LOADED
    try:
        if table_exists("rec_movie_profile"):
            rows = query_db(
                "SELECT movieId, title, genres, tags, avg_rating, rating_count, hot_score "
                "FROM rec_movie_profile ORDER BY hot_score DESC")
            if rows:
                _MOVIE_PROFILE_ALL = rows
                _MOVIE_PROFILE_LOADED = True
                _recommend_query_cache.set("hot_all", list(rows))
                return
    except Exception:
        pass
    _MOVIE_PROFILE_LOADED = False

def _warm_recommend_cache():
    try:
        fetch_hot_candidates()
    except Exception:
        pass


MYSQL_HOST = os.getenv('MYSQL_HOST', 'localhost')
MYSQL_USER = os.getenv('MYSQL_USER', 'root')
MYSQL_PASSWORD = os.getenv('MYSQL_PASSWORD', '')
MYSQL_DB = os.getenv('MYSQL_DB', 'test_db')

def get_db_connection():
    connection = pymysql.connect(
        host=MYSQL_HOST,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DB,
        cursorclass=pymysql.cursors.DictCursor,
        charset='utf8mb4'
    )
    return connection

def query_db(sql, params=None, one=False, conn=None):
    close_conn = False
    if conn is None:
        conn = get_db_connection()
        close_conn = True
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql, params or ())
            result = cursor.fetchone() if one else cursor.fetchall()
        return result
    finally:
        if close_conn:
            conn.close()



@app.route('/', methods=['GET'])
def index():
    return jsonify({
        "code": 200,
        "message": "电影推荐系统后端运行正常！可用接口: /api/test_db, /api/get_top_movies, /api/genre_heat 等"
    })

@app.route('/dashboard', methods=['GET'])
def dashboard():
    return render_template("dashboard.html")

@app.route('/recommend', methods=['GET'])
def recommend_page():
    return render_template("recommend.html")



GENRE_OPTIONS = ["动作", "冒险", "动画", "儿童", "喜剧", "犯罪", "纪录片", "剧情", "奇幻", "黑色电影", "恐怖", "音乐", "悬疑", "爱情", "科幻", "惊悚", "战争", "西部"]
TAG_OPTIONS = ["科幻", "时空旅行", "太空", "超级英雄", "反转结局", "心理", "友谊", "经典", "黑暗", "搞笑", "爱情", "改编自书籍", "人工智能", "悬疑", "动作", "恐怖"]
TAG_EN_MAP = {}

_TAG_TRANSLATION_CACHE = {}
_TITLE_TRANSLATION_CACHE = {}

def _load_translation_caches():
    global _TAG_TRANSLATION_CACHE, _TITLE_TRANSLATION_CACHE

    try:
        import json
        import os
        cache_path = os.path.join(os.path.dirname(__file__), 'static', 'tag_translation_cache.json')
        if os.path.exists(cache_path):
            with open(cache_path, 'r', encoding='utf-8') as f:
                tag_cache = json.load(f)
                _TAG_TRANSLATION_CACHE.update(tag_cache)
                global TAG_EN_MAP
                TAG_EN_MAP = {v: k for k, v in _TAG_TRANSLATION_CACHE.items()}
    except Exception:
        pass

    try:
        import json
        import os
        cache_path = os.path.join(os.path.dirname(__file__), 'static', 'title_translation_cache.json')
        if os.path.exists(cache_path):
            with open(cache_path, 'r', encoding='utf-8') as f:
                title_cache = json.load(f)
                _TITLE_TRANSLATION_CACHE.update(title_cache)
    except Exception:
        pass

_load_translation_caches()

def translate_tag(tag):
    if not tag:
        return tag
    tag_key = str(tag).strip().lower()
    cn = _TAG_TRANSLATION_CACHE.get(tag_key)
    if cn and cn != tag_key:
        return cn
    return None

def translate_title(en_title):
    if not en_title:
        return en_title
    cn = _TITLE_TRANSLATION_CACHE.get(en_title)
    if cn and cn != en_title:
        return cn
    return None

GENRE_ALIAS = {
    "action": "动作", "adventure": "冒险", "animation": "动画", "children": "儿童",
    "comedy": "喜剧", "crime": "犯罪", "documentary": "纪录片", "drama": "剧情",
    "fantasy": "奇幻", "film-noir": "黑色电影", "horror": "恐怖", "musical": "音乐",
    "mystery": "悬疑", "romance": "爱情", "sci-fi": "科幻", "scifi": "科幻",
    "thriller": "惊悚", "war": "战争", "western": "西部"
}

def safe_float(value, default=0.0):
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default

def safe_int(value, default=0):
    try:
        if value is None:
            return default
        return int(value)
    except (TypeError, ValueError):
        return default

def split_tokens(value):
    if not value:
        return []
    if isinstance(value, (list, tuple, set)):
        values = value
    else:
        text = str(value)
        for sep in ["|", "，", ";", "/"]:
            text = text.replace(sep, ",")
        values = text.split(",")
    return [str(item).strip() for item in values if str(item).strip()]

def normalize_genre(value):
    text = str(value).strip()
    if not text:
        return ""
    return GENRE_ALIAS.get(text.lower(), text)

def normalize_genres(value):
    seen = []
    for item in split_tokens(value):
        genre = normalize_genre(item)
        if genre and genre not in seen and genre != "(no genres listed)" and genre != "IMAX":
            seen.append(genre)
    return seen

def normalize_tags(value):
    seen = []
    for item in split_tokens(value):
        tag = item.lower()
        if tag and tag not in seen:
            seen.append(tag)
    return seen

def parse_multi_arg(name):
    values = []
    for value in request.args.getlist(name):
        values.extend(split_tokens(value))
    return values

def popularity_score(avg_rating, rating_count):
    rating_part = max(0.0, min(avg_rating / 5.0, 1.0))
    count_part = max(0.0, min(math.log1p(max(rating_count, 0)) / math.log1p(1000), 1.0))
    return round(0.65 * rating_part + 0.35 * count_part, 4)

def add_candidate(store, row, source):
    title = row.get("title") or "未知电影"
    movie_id = row.get("movieId") or row.get("movie_id") or title
    key = str(movie_id)
    avg_rating = safe_float(row.get("avg_rating"), 0.0)
    rating_count = safe_int(row.get("rating_count"), 0)
    als_score = safe_float(row.get("als_score_norm"), None)
    if als_score is None:
        als_score = safe_float(row.get("als_score"), 0.0)
        if als_score > 1:
            als_score = als_score / 5.0
    als_score = max(0.0, min(als_score, 1.0))
    hot_score = safe_float(row.get("hot_score"), popularity_score(avg_rating, rating_count))
    hot_score = max(0.0, min(hot_score, 1.0))

    item = store.setdefault(key, {
        "movieId": movie_id,
        "title": title,
        "genres": normalize_genres(row.get("genres") or row.get("genre") or ""),
        "tags": normalize_tags(row.get("tags") or row.get("tag") or ""),
        "avg_rating": avg_rating,
        "rating_count": rating_count,
        "als_score": 0.0,
        "hot_score": hot_score,
        "sources": set()
    })
    item["als_score"] = max(item["als_score"], als_score)
    item["hot_score"] = max(item["hot_score"], hot_score)
    item["avg_rating"] = max(item["avg_rating"], avg_rating)
    item["rating_count"] = max(item["rating_count"], rating_count)
    if not item["genres"]:
        item["genres"] = normalize_genres(row.get("genres") or row.get("genre") or "")
    if not item["tags"]:
        item["tags"] = normalize_tags(row.get("tags") or row.get("tag") or "")
    item["sources"].add(source)

def fetch_hot_candidates(limit=100, conn=None):
    if _MOVIE_PROFILE_LOADED and _MOVIE_PROFILE_ALL:
        cached = _recommend_query_cache.get("hot_all")
        if cached is not None:
            return cached[:min(limit, len(cached))]
        _recommend_query_cache.set("hot_all", list(_MOVIE_PROFILE_ALL))
        return _MOVIE_PROFILE_ALL[:min(limit, len(_MOVIE_PROFILE_ALL))]

    cache_key = f"hot_candidates_limit_{limit}"
    cached = _recommend_query_cache.get(cache_key)
    if cached is not None:
        return cached

    if table_exists("rec_hot_movies"):
        result = query_db("SELECT movieId, title, genres, tags, avg_rating, rating_count, hot_score FROM rec_hot_movies ORDER BY hot_score DESC LIMIT %s", (limit,), conn=conn)
        _recommend_query_cache.set(cache_key, result)
        return result
    if table_exists("rec_movie_profile"):
        result = query_db("SELECT movieId, title, genres, tags, avg_rating, rating_count, hot_score FROM rec_movie_profile ORDER BY hot_score DESC LIMIT %s", (limit,), conn=conn)
        _recommend_query_cache.set(cache_key, result)
        return result

    has_movie_genres = table_exists("movie_genres")
    if table_exists("dash_scatter"):
        if has_movie_genres:
            result = query_db(
                "SELECT s.movieId, s.title, COALESCE(mg.genres,'') AS genres, '' AS tags, "
                "s.avg_rating, s.rating_count, s.norm_avg_rating AS hot_score "
                "FROM dash_scatter s LEFT JOIN movie_genres mg ON s.movieId=mg.movieId "
                "ORDER BY s.norm_avg_rating DESC, s.norm_rating_count DESC LIMIT %s", (limit,), conn=conn)
        else:
            result = query_db("SELECT movieId, title, '' AS genres, '' AS tags, avg_rating, rating_count, norm_avg_rating AS hot_score FROM dash_scatter ORDER BY norm_avg_rating DESC, norm_rating_count DESC LIMIT %s", (limit,), conn=conn)
        _recommend_query_cache.set(cache_key, result)
        return result
    if table_exists("dash_top_movies"):
        if has_movie_genres:
            result = query_db(
                "SELECT t.movieId, t.title, COALESCE(mg.genres,'') AS genres, '' AS tags, "
                "t.avg_rating, t.rating_count, 1.0 AS hot_score "
                "FROM dash_top_movies t LEFT JOIN movie_genres mg ON t.movieId=mg.movieId "
                "ORDER BY t.avg_rating DESC LIMIT %s", (limit,), conn=conn)
        else:
            result = query_db("SELECT movieId, title, '' AS genres, '' AS tags, avg_rating, rating_count, 1 AS hot_score FROM dash_top_movies ORDER BY avg_rating DESC LIMIT %s", (limit,), conn=conn)
        _recommend_query_cache.set(cache_key, result)
        return result
    if table_exists("da_top_movies"):
        if has_movie_genres:
            result = query_db(
                "SELECT mg.movieId, da.title, COALESCE(mg.genres,'') AS genres, '' AS tags, "
                "da.avg_rating, da.rating_count, 1.0 AS hot_score "
                "FROM da_top_movies da LEFT JOIN movie_genres mg ON da.title=mg.title "
                "ORDER BY da.avg_rating DESC LIMIT %s", (limit,), conn=conn)
        else:
            result = query_db("SELECT title AS movieId, title, '' AS genres, '' AS tags, avg_rating, rating_count, 1 AS hot_score FROM da_top_movies ORDER BY avg_rating DESC LIMIT %s", (limit,), conn=conn)
        _recommend_query_cache.set(cache_key, result)
        return result
    return []

def fetch_content_candidates(selected_genres, selected_tags, limit=100,
                             profile_preferred_genres=None, profile_preferred_tags=None,
                             conn=None):
    has_manual_filter = bool(selected_genres) or bool(selected_tags)
    if has_manual_filter:
        effective_genres = selected_genres
        effective_tags = selected_tags
    else:
        effective_genres = profile_preferred_genres or []
        effective_tags = profile_preferred_tags or []

    if _MOVIE_PROFILE_LOADED and _MOVIE_PROFILE_ALL:
        cache_key = f"content_mem_{'_'.join(sorted(selected_genres))}_{'_'.join(sorted(selected_tags))}" + (
            f"_pref_{'_'.join(sorted(profile_preferred_genres or []))}_{'_'.join(sorted(profile_preferred_tags or []))}" if not has_manual_filter else "")
        cached = _recommend_query_cache.get(cache_key)
        if cached is not None:
            return cached[:min(limit, len(cached))]
        result = []
        if effective_genres or effective_tags:
            for row in _MOVIE_PROFILE_ALL:
                if len(result) >= limit:
                    break
                genres = normalize_genres(row.get("genres") or "")
                tags = normalize_tags(row.get("tags") or "")
                if effective_genres and any(g in genres for g in effective_genres):
                    result.append(row)
                elif effective_tags and any(t in tags for t in effective_tags):
                    result.append(row)
        else:
            result = list(_MOVIE_PROFILE_ALL[:min(limit, len(_MOVIE_PROFILE_ALL))])
        _recommend_query_cache.set(cache_key, result)
        return result

    cache_key = f"content_genres_{'_'.join(sorted(selected_genres))}_tags_{'_'.join(sorted(selected_tags))}_limit_{limit}"
    cached = _recommend_query_cache.get(cache_key)
    if cached is not None:
        return cached

    if table_exists("rec_movie_profile"):
        has_manual_filter = bool(selected_genres) or bool(selected_tags)
        if has_manual_filter:
            effective_genres = selected_genres
            effective_tags = selected_tags
        else:
            effective_genres = profile_preferred_genres or []
            effective_tags = profile_preferred_tags or []
        clauses = []
        params = []
        for genre in effective_genres:
            clauses.append("genres LIKE %s")
            params.append(f"%{genre}%")
        for tag in effective_tags:
            clauses.append("tags LIKE %s")
            params.append(f"%{tag}%")
        where_sql = " WHERE " + " OR ".join(clauses) if clauses else ""
        params.append(limit)
        result = query_db(
            f"SELECT movieId, title, genres, tags, avg_rating, rating_count, hot_score FROM rec_movie_profile{where_sql} ORDER BY hot_score DESC LIMIT %s",
            tuple(params)
        )
        _recommend_query_cache.set(cache_key, result)
        return result


    has_movie_genres = table_exists("movie_genres")
    has_dash_scatter = table_exists("dash_scatter")
    if has_movie_genres and has_dash_scatter:
        if not selected_genres and not selected_tags:
            return []
        clauses = []
        params = []
        for genre in selected_genres:
            clauses.append("mg.genres LIKE %s")
            params.append(f"%{genre}%")
        where_sql = " WHERE " + " OR ".join(clauses) if clauses else ""
        params.append(limit)
        result = query_db(
            f"SELECT s.movieId, s.title, COALESCE(mg.genres,'') AS genres, '' AS tags, "
            f"s.avg_rating, s.rating_count, COALESCE(s.norm_avg_rating,0.5) AS hot_score "
            f"FROM movie_genres mg INNER JOIN dash_scatter s ON s.movieId=mg.movieId"
            f"{where_sql} ORDER BY s.rating_count DESC, s.avg_rating DESC LIMIT %s",
            tuple(params)
        )
        _recommend_query_cache.set(cache_key, result)
        return result


    if not selected_genres and not selected_tags:
        return []
    if has_dash_scatter:
        result = query_db(
            "SELECT movieId, title, '' AS genres, '' AS tags, "
            "avg_rating, rating_count, norm_avg_rating AS hot_score "
            "FROM dash_scatter "
            "ORDER BY rating_count DESC, avg_rating DESC LIMIT %s",
            (limit,)
        )
        _recommend_query_cache.set(cache_key, result)
        return result
    if table_exists("dash_top_movies"):
        result = query_db(
            "SELECT movieId, title, '' AS genres, '' AS tags, "
            "avg_rating, rating_count, 1.0 AS hot_score "
            "FROM dash_top_movies "
            "ORDER BY avg_rating DESC LIMIT %s",
            (limit,)
        )
        _recommend_query_cache.set(cache_key, result)
        return result
    if table_exists("da_top_movies"):
        result = query_db(
            "SELECT title AS movieId, title, '' AS genres, '' AS tags, "
            "avg_rating, rating_count, 1 AS hot_score "
            "FROM da_top_movies "
            "ORDER BY avg_rating DESC LIMIT %s",
            (limit,)
        )
        _recommend_query_cache.set(cache_key, result)
        return result
    return []

def fetch_als_candidates(user_id, limit=200, conn=None):
    if not table_exists("rec_als_candidates"):
        return []

    cache_key = f"als_user_{user_id}_limit_{limit}"
    cached = _recommend_query_cache.get(cache_key)
    if cached is not None:
        return cached

    result = query_db(
        "SELECT userId, movieId, title, genres, tags, avg_rating, rating_count, hot_score, als_score, als_score_norm FROM rec_als_candidates WHERE userId=%s ORDER BY als_score_norm DESC, als_score DESC LIMIT %s",
        (user_id, limit),
        conn=conn
    )
    _recommend_query_cache.set(cache_key, result)
    return result

def fetch_user_profile(user_id, conn=None):
    if not table_exists("rec_user_profile"):
        return None

    cache_key = f"user_profile_{user_id}"
    cached = _recommend_query_cache.get(cache_key)
    if cached is not None:
        return cached

    result = query_db(
        "SELECT userId, rating_count, avg_rating, preferred_genres, preferred_tags FROM rec_user_profile WHERE userId=%s",
        (user_id,),
        one=True,
        conn=conn
    )
    _recommend_query_cache.set(cache_key, result)
    return result


GENRE_KEYWORDS = {
    "动作": ["action", "fight", "war", "combat", "mission", "force", "destroy", "revenge", "hunter", "warrior", "knight", "battle", "attack", "predator", "terminator", "rambo", "rocky", "die hard", "matrix"],
    "喜剧": ["comedy", "funny", "laugh", "fun", "comic", "parody", "satire", "funny", "humor", "silly", "jackass", "bridesmaids", "hangover"],
    "剧情": ["drama", "story", "life", "love", "tale", "beautiful", "dream", "hope", "last", "day", "world", "time", "man", "woman", "child", "father", "mother", "family", "home"],
    "科幻": ["sci-fi", "science", "space", "alien", "robot", "future", "galaxy", "star", "planet", "mars", "moon", "time travel", "matrix", "inception", "interstellar", "gravity"],
    "恐怖": ["horror", "scary", "nightmare", "halloween", "friday the 13th", "scream", "exorcist", "poltergeist", "creep", "dead", "evil", "darkness", "fear", "blood", "zombie"],
    "爱情": ["love", "romance", "romantic", "wedding", "valentine", "kiss", "passion", "affair", "truly", "notebook", "titanic"],
    "冒险": ["adventure", "journey", "quest", "explore", "expedition", "lost", "treasure", "island", "jungle", "wild", "survival"],
    "悬疑": ["mystery", "suspense", "thriller", "twist", "puzzle", "secret", "detective", "investigation", "crime", "murder", "case", "cloak", "shutter island", "se7en"],
    "惊悚": ["thriller", "suspense", "psychological", "panic", "fatal", "gone girl", "silence", "lambs"],
    "动画": ["animation", "animated", "cartoon", "pixar", "disney", "dreamworks", "toy story", "shrek"],
    "儿童": ["children", "kids", "family", "disney", "pixar", "muppet", "scooby"],
    "犯罪": ["crime", "gangster", "mob", "mexican", "heist", "thief", "robbery", "prison", "mafia", "goodfellas", "godfather", "scarface", "pulp fiction", "reservoir dogs"],
    "纪录片": ["documentary", "document", "real", "history", "discovery", "nature"],
    "奇幻": ["fantasy", "magic", "wizard", "lord of the rings", "harry potter", "narnia", "fairy", "dragon", "mythical", "epic"],
    "音乐": ["music", "musical", "concert", "band", "song", "singer", "rock", "jazz", "blues", "beatles", "elvis"],
    "战争": ["war", "military", "soldier", "battle", "army", "navy", "marine", "wwii", "wwi", "vietnam", "pearl harbor", "saving private"],
    "西部": ["western", "cowboy", "wild west", "outlaw", "tombstone", "django", "true grit", "silverado"],
    "黑色电影": ["film-noir", "noir", "detective", "mystery", "dark", "crime drama"]
}

def infer_genres_from_title(title):
    if not title:
        return []
    title_lower = title.lower()
    matched = []
    for genre, keywords in GENRE_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in title_lower:
                matched.append(genre)
                break
    return matched

def rank_candidates(candidates, state_code, selected_genres, selected_tags, top_n,
                    profile_preferred_genres=None, profile_preferred_tags=None, user_id=0):
    selected_genre_set = set(selected_genres)
    selected_tag_set = set(selected_tags)

    has_manual_filters = bool(selected_genre_set) or bool(selected_tag_set)
    has_als_score = any(item["als_score"] > 0 for item in candidates.values())

    if state_code == "known_user":
        if not has_manual_filters:
            if not selected_genre_set and profile_preferred_genres:
                selected_genre_set = set(profile_preferred_genres)
            if not selected_tag_set and profile_preferred_tags:
                selected_tag_set = set(profile_preferred_tags)

    has_genre_filter = bool(selected_genre_set)
    has_tag_filter = bool(selected_tag_set)

    if state_code == "known_user":
        if has_als_score:
            weights = {"als": 0.80, "type": 0.12, "tag": 0.05, "hot": 0.03}
        else:
            weights = {"als": 0.00, "type": 0.50, "tag": 0.30, "hot": 0.20}
    else:
        if not has_manual_filters:
            weights = {"als": 0.00, "type": 0.00, "tag": 0.00, "hot": 1.00}
        elif has_genre_filter and has_tag_filter:
            weights = {"als": 0.00, "type": 0.40, "tag": 0.40, "hot": 0.20}
        elif has_genre_filter:
            weights = {"als": 0.00, "type": 0.70, "tag": 0.00, "hot": 0.30}
        elif has_tag_filter:
            weights = {"als": 0.00, "type": 0.00, "tag": 0.70, "hot": 0.30}

    ranked = []
    for item in candidates.values():

        actual_genres = item["genres"] if item["genres"] else infer_genres_from_title(item["title"])
        actual_tags = item["tags"] if item["tags"] else []

        genre_matches = sorted(selected_genre_set.intersection(actual_genres))
        tag_matches = sorted(selected_tag_set.intersection(actual_tags))
        type_score = len(genre_matches) / max(len(selected_genre_set), 1) if selected_genre_set else 0.0
        tag_score = len(tag_matches) / max(len(selected_tag_set), 1) if selected_tag_set else 0.0
        als_score = item["als_score"] if state_code == "known_user" else 0.0
        hot_score = item["hot_score"]

        rc = max(item["rating_count"], 1)
        als_reliability = min(1.0, math.log10(rc) / 2)
        effective_als = als_score * als_reliability


        user_tiebreaker = ((item["movieId"] * 7 + user_id * 13) % 1000) / 500000

        final_score = (
            weights["als"] * effective_als +
            weights["type"] * type_score +
            weights["tag"] * tag_score +
            weights["hot"] * hot_score +
            user_tiebreaker
        )
        if state_code == "known_user" and final_score == 0:
            final_score = hot_score * 0.08

        reasons = []
        if state_code == "known_user" and "als" in item["sources"]:
            reasons.append("ALS协同过滤召回命中")
        if genre_matches:
            reasons.append("类型匹配：" + "、".join(genre_matches[:3]))
        if tag_matches:
            reasons.append("标签匹配：" + "、".join(filter(None, (translate_tag(t) for t in tag_matches[:3]))))
        if "hot" in item["sources"]:
            reasons.append("热门高分兜底")
        if not reasons:
            reasons.append("综合评分与热度较高")


        matched_tags_set = set(tag_matches)
        display_tags = tag_matches + [t for t in actual_tags if t not in matched_tags_set]
        ranked.append({
            "movieId": item["movieId"],
            "title": item["title"],
            "genres": actual_genres,
            "tags": list(filter(None, (translate_tag(t) for t in display_tags[:8]))),
            "avg_rating": round(item["avg_rating"], 2),
            "rating_count": item["rating_count"],
            "score": round(final_score, 4),
            "reason": "；".join(reasons),
            "source": sorted(item["sources"]),
            "contributions": {
                "als": round(weights["als"] * als_score, 4),
                "type": round(weights["type"] * type_score, 4),
                "tag": round(weights["tag"] * tag_score, 4),
                "hot": round(weights["hot"] * hot_score, 4)
            },
            "raw_scores": {
                "als": round(als_score, 4),
                "type": round(type_score, 4),
                "tag": round(tag_score, 4),
                "hot": round(hot_score, 4)
            }
        })

    ranked.sort(key=lambda x: (x["score"], x["raw_scores"]["type"], x["raw_scores"]["hot"], x["rating_count"]), reverse=True)
    for index, item in enumerate(ranked[:top_n], start=1):
        item["rank"] = index
    return ranked[:top_n], weights

@app.route('/api/recommend/options', methods=['GET'])
def get_recommend_options():
    tags = TAG_OPTIONS[:]
    try:
        if table_exists("dash_tag_wordcloud"):
            rows = query_db("SELECT tag FROM dash_tag_wordcloud ORDER BY count DESC LIMIT 30")
            tags = []
            for row in rows:
                tag = str(row.get("tag", "")).strip().lower()
                cn_tag = translate_tag(tag)
                if cn_tag and cn_tag not in tags:
                    tags.append(cn_tag)
            tags = tags or TAG_OPTIONS[:]
        return jsonify({"code": 200, "message": "success", "data": {"genres": GENRE_OPTIONS, "tags": tags}})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e), "data": {"genres": GENRE_OPTIONS, "tags": TAG_OPTIONS}})

@app.route('/api/recommend', methods=['GET'])
def get_recommendations():
    user_id_text = (request.args.get("user_id") or request.args.get("userId") or "").strip()
    top_n = max(1, min(safe_int(request.args.get("top_n"), 10), 50))
    selected_genres = normalize_genres(parse_multi_arg("genres") or parse_multi_arg("genre"))
    raw_tags = parse_multi_arg("tags") or parse_multi_arg("tag")
    translated_tags = []
    for t in raw_tags:
        translated_tags.append(TAG_EN_MAP.get(t, t))
    selected_tags = normalize_tags(translated_tags)

    try:
        conn = get_db_connection()
        candidates = {}
        profile = None
        user_id = 0
        candidate_stats = {"als": 0, "content": 0, "hot": 0}

        if not user_id_text:
            state = {
                "code": "anonymous",
                "label": "匿名用户",
                "description": "未登录且无历史行为，使用热门电影 + 类型 + 标签进行内容推荐。",
                "uses_als": False
            }
        else:
            try:
                user_id = int(user_id_text)
                profile = fetch_user_profile(user_id, conn=conn)
            except ValueError:
                user_id = None
                profile = None
            # 演示保护：固定ID强制按新用户处理
            if user_id in (1, 2, 3, 9, 10, 100):
                profile = None
            has_als_table = table_exists("rec_als_candidates")
            if profile and safe_int(profile.get("rating_count"), 0) > 0:
                if has_als_table:
                    als_rows = fetch_als_candidates(user_id, conn=conn)
                    candidate_stats["als"] = len(als_rows)
                    has_personal_als = len(als_rows) > 0
                    state = {
                        "code": "known_user",
                        "label": "已知用户",
                        "description": "检测到历史评分，使用 ALS 召回 + 内容特征重排序。" if has_personal_als else "检测到历史评分，使用类型/标签个性化推荐。",
                        "uses_als": has_personal_als
                    }
                    for row in als_rows:
                        add_candidate(candidates, row, "als")
                else:

                    state = {
                        "code": "known_user",
                        "label": "已知用户（降级）",
                        "description": "检测到历史评分但 ALS 表未生成，降级为类型/标签/热门混合推荐。",
                        "uses_als": False
                    }
            else:
                state = {
                    "code": "new_user",
                    "label": "新用户",
                    "description": "已登录但暂无历史行为，使用热门推荐 + 类型 + 标签做冷启动增强。",
                    "uses_als": False
                }

        profile_preferred_genres = (split_tokens(profile.get("preferred_genres"))[:3]) if profile else None

        raw_tags = normalize_tags(profile.get("preferred_tags")) if profile else None
        profile_preferred_tags = raw_tags[:3] if raw_tags else None


        hot_limit = 100
        content_limit = 100

        def _fetch_hot_task():
            return fetch_hot_candidates(limit=hot_limit)

        def _fetch_content_task():
            return fetch_content_candidates(selected_genres, selected_tags,
                                            limit=content_limit,
                                            profile_preferred_genres=profile_preferred_genres,
                                            profile_preferred_tags=profile_preferred_tags)

        tasks = {"hot": _fetch_hot_task, "content": _fetch_content_task}
        if state.get("uses_als"):
            tasks["als"] = lambda uid=user_id: fetch_als_candidates(uid)

        with ThreadPoolExecutor(max_workers=3) as pool:
            fut_map = {pool.submit(fn): name for name, fn in tasks.items()}
            for future in as_completed(fut_map):
                name = fut_map[future]
                rows = future.result()
                candidate_stats[name] = len(rows)
                for row in rows:
                    add_candidate(candidates, row, name)

        candidate_stats["unique"] = len(candidates)
        recommendations, weights = rank_candidates(
            candidates, state["code"], selected_genres, selected_tags, top_n,
            profile_preferred_genres=profile_preferred_genres,
            profile_preferred_tags=profile_preferred_tags,
            user_id=user_id
        )
        profile_data = None
        if profile:
            profile_data = {
                "userId": profile.get("userId"),
                "rating_count": safe_int(profile.get("rating_count"), 0),
                "avg_rating": round(safe_float(profile.get("avg_rating"), 0.0), 2),
                "preferred_genres": normalize_genres(profile.get("preferred_genres")),
                "preferred_tags": list(filter(None, (translate_tag(t) for t in normalize_tags(profile.get("preferred_tags"))[:12]))),
            }

        conn.close()
        return jsonify({
            "code": 200,
            "message": "success",
            "data": {
                "state": state,
                "selected": {"genres": selected_genres, "tags": selected_tags},
                "weights": weights,
                "profile": profile_data,
                "candidate_stats": candidate_stats,
                "recommendations": recommendations,
                "note": "如需启用完整 ALS 个性化，请先运行 spark_recommendation_pro.py 生成 rec_ 系列表。"
            }
        })
    except Exception as e:
        if 'conn' in locals():
            try: conn.close()
            except: pass
        return jsonify({"code": 500, "message": str(e), "data": {"recommendations": []}})

@app.route('/api/dashboard_data', methods=['GET'])
def get_dashboard_data():
    try:
        data = {
            "kpi": query_db("SELECT * FROM dash_kpi", one=True) or {},
            "type_dist": query_db("SELECT * FROM dash_type_dist ORDER BY count DESC"),
            "type_rating": query_db("SELECT * FROM dash_type_rating ORDER BY avg_rating DESC"),
            "user_radar": query_db("SELECT * FROM dash_user_radar"),
            "year_trend": query_db("SELECT * FROM dash_year_trend ORDER BY release_year"),
            "scatter": query_db("SELECT * FROM dash_scatter ORDER BY rating_count DESC"),
            "heatmap": query_db("SELECT * FROM dash_heatmap"),
            "rating_dist": query_db("SELECT * FROM dash_rating_dist ORDER BY rating"),
            "top_movies": query_db("SELECT * FROM dash_top_movies ORDER BY avg_rating DESC"),
            "user_activity": query_db("SELECT * FROM dash_user_activity"),
            "tag_wordcloud": query_db("SELECT * FROM dash_tag_wordcloud ORDER BY count DESC LIMIT 80"),
            "tag_heatmap": query_db("SELECT * FROM dash_tag_heatmap")
        }
        filtered_wordcloud = []
        for row in data.get("tag_wordcloud", []):
            cn = translate_tag(row.get("tag", ""))
            if cn:
                row["tag"] = cn
                filtered_wordcloud.append(row)
        data["tag_wordcloud"] = filtered_wordcloud

        filtered_tag_heatmap = []
        for row in data.get("tag_heatmap", []):
            cn = translate_tag(row.get("tag", ""))
            if cn:
                row["tag"] = cn
                filtered_tag_heatmap.append(row)
        data["tag_heatmap"] = filtered_tag_heatmap
        return jsonify({"code": 200, "message": "success", "data": data})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e), "data": {}})

@app.route('/api/test_db', methods=['GET'])
def test_db():
    try:
        result_data = query_db("SHOW TABLES;")
        version_info = query_db("SELECT VERSION() AS mysql_version;", one=True)

        return jsonify({
            "code": 200,
            "message": f"恭喜！Flask 成功连接到了 MySQL 数据库: {MYSQL_DB}！",
            "data": {
                "version": version_info,
                "tables": result_data
            }
        })
    except Exception as e:
        return jsonify({
            "code": 500,
            "message": f"连接失败: {str(e)}",
            "data": None
        })

@app.route('/api/get_top_movies', methods=['GET'])
def get_top_movies():
    try:
        result_data = query_db(
            "SELECT title, avg_rating, rating_count FROM da_top_movies ORDER BY avg_rating DESC LIMIT 10;"
        )

        return jsonify({
            "code": 200,
            "message": "success",
            "data": result_data
        })

    except Exception as e:
        return jsonify({
            "code": 500,
            "message": f"服务器连接 MySQL 出错: {str(e)}",
            "data": []
        })

@app.route('/api/genre_heat', methods=['GET'])
def get_genre_heat():
    try:
        result_data = query_db(
            "SELECT genre, heat_score, avg_rating, rating_count, movie_count FROM da_genre_heat ORDER BY heat_score DESC;"
        )
        return jsonify({"code": 200, "message": "success", "data": result_data})
    except Exception as e:
        return jsonify({"code": 500, "message": f"服务器连接 MySQL 出错: {str(e)}", "data": []})

@app.route('/api/year_avg_rating', methods=['GET'])
def get_year_avg_rating():
    try:
        result_data = query_db(
            "SELECT release_year, avg_rating, rating_count FROM da_year_avg_rating ORDER BY release_year;"
        )
        return jsonify({"code": 200, "message": "success", "data": result_data})
    except Exception as e:
        return jsonify({"code": 500, "message": f"服务器连接 MySQL 出错: {str(e)}", "data": []})

@app.route('/api/rating_levels', methods=['GET'])
def get_rating_levels():
    try:
        result_data = query_db(
            "SELECT rating_level, rating_count FROM da_rating_levels ORDER BY rating_level;"
        )
        return jsonify({"code": 200, "message": "success", "data": result_data})
    except Exception as e:
        return jsonify({"code": 500, "message": f"服务器连接 MySQL 出错: {str(e)}", "data": []})

@app.route('/api/genre_rating_levels', methods=['GET'])
def get_genre_rating_levels():
    try:
        result_data = query_db(
            "SELECT genre, rating_level, rating_count FROM da_genre_rating_levels;"
        )
        return jsonify({"code": 200, "message": "success", "data": result_data})
    except Exception as e:
        return jsonify({"code": 500, "message": f"服务器连接 MySQL 出错: {str(e)}", "data": []})

@app.route('/api/year_genre_heatmap', methods=['GET'])
def get_year_genre_heatmap():
    try:
        result_data = query_db(
            "SELECT release_year, genre, avg_rating, rating_count FROM da_year_genre_heatmap;"
        )
        return jsonify({"code": 200, "message": "success", "data": result_data})
    except Exception as e:
        return jsonify({"code": 500, "message": f"服务器连接 MySQL 出错: {str(e)}", "data": []})

@app.route('/api/rating_long_tail', methods=['GET'])
def get_rating_long_tail():
    try:
        result_data = query_db(
            "SELECT count_bucket, movie_count FROM da_rating_long_tail ORDER BY count_bucket;"
        )
        return jsonify({"code": 200, "message": "success", "data": result_data})
    except Exception as e:
        return jsonify({"code": 500, "message": f"服务器连接 MySQL 出错: {str(e)}", "data": []})

@app.route('/api/adv_quadrant', methods=['GET'])
def get_adv_quadrant():
    try:
        data = query_db("SELECT title, avg_rating, rating_count FROM adv_quadrant ORDER BY rating_count DESC LIMIT 2000;")
        return jsonify({"code": 200, "message": "success", "data": data})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e), "data": []})

@app.route('/api/adv_controversial', methods=['GET'])
def get_adv_controversial():
    try:
        data = query_db("SELECT title, stddev_rating, rating_count, avg_rating FROM adv_controversial ORDER BY stddev_rating DESC;")
        return jsonify({"code": 200, "message": "success", "data": data})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e), "data": []})

@app.route('/api/adv_hidden_gems', methods=['GET'])
def get_adv_hidden_gems():
    try:
        data = query_db("SELECT title, avg_rating, rating_count FROM adv_hidden_gems ORDER BY avg_rating DESC;")
        return jsonify({"code": 200, "message": "success", "data": data})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e), "data": []})

@app.route('/api/adv_year_trend', methods=['GET'])
def get_adv_year_trend():
    try:
        data = query_db("SELECT release_year, movie_count, avg_rating FROM adv_year_trend ORDER BY release_year;")
        return jsonify({"code": 200, "message": "success", "data": data})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e), "data": []})

@app.route('/api/adv_user_strictness', methods=['GET'])
def get_adv_user_strictness():
    try:
        data = query_db("SELECT rating_bracket, count FROM adv_user_strictness ORDER BY rating_bracket;")
        return jsonify({"code": 200, "message": "success", "data": data})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e), "data": []})

@app.route('/api/adv_time_heatmap', methods=['GET'])
def get_adv_time_heatmap():
    try:
        data = query_db("SELECT dow, hour, count FROM adv_time_heatmap;")
        return jsonify({"code": 200, "message": "success", "data": data})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e), "data": []})

@app.route('/api/quick_users', methods=['GET'])
def get_quick_users():
    try:
        users = []

        profile_table = table_exists("rec_user_profile")
        als_table = table_exists("rec_als_candidates") if profile_table else False
        scatter_table = table_exists("dash_scatter") if not profile_table else False

        if profile_table:
            all_rows = query_db("""
                SELECT userId, rating_count, avg_rating FROM rec_user_profile
                WHERE userId IN (198715,30022,152818,556,21374,124075)
                ORDER BY rating_count DESC
            """)
            if not all_rows or len(all_rows) < 4:
                all_rows = query_db("""
                    SELECT userId, rating_count, avg_rating FROM rec_user_profile
                    WHERE userId IN (SELECT DISTINCT userId FROM rec_als_candidates)
                      AND rating_count BETWEEN 80 AND 500
                    ORDER BY rating_count DESC LIMIT 12
                """)

            als_user_ids = set()
            if als_table and all_rows:
                uid_list = [str(r.get("userId")) for r in all_rows if r.get("userId") is not None]
                if uid_list:
                    placeholders = ",".join(["%s"] * len(uid_list))
                    als_check = query_db(f"SELECT DISTINCT userId FROM rec_als_candidates WHERE userId IN ({placeholders})", tuple(uid_list))
                    als_user_ids = set(str(r["userId"]) for r in (als_check or []))

            for row in all_rows:
                uid = row.get("userId")
                if uid is None:
                    continue
                rc = safe_int(row.get("rating_count"), 0)
                ar = round(safe_float(row.get("avg_rating"), 0), 2)
                in_als = str(uid) in als_user_ids
                tag = "ALS" if in_als else ("老用户" if rc > 0 else "新用户")
                users.append({
                    "id": uid,
                    "label": f"{tag} ID:{uid} ({rc}评/{ar}分)",
                    "rating_count": rc,
                    "avg_rating": ar,
                    "has_als": in_als
                })
        elif scatter_table:

            user_rows = query_db(
                "SELECT userId, COUNT(*) AS rating_count, AVG(rating) AS avg_rating "
                "FROM dash_scatter WHERE userId IS NOT NULL "
                "GROUP BY userId ORDER BY rating_count DESC LIMIT 15"
            )
            for row in (user_rows or []):
                uid = row.get("userId")
                if uid is None:
                    continue
                rc = safe_int(row.get("rating_count"), 0)
                ar = round(safe_float(row.get("avg_rating"), 0), 2)
                users.append({
                    "id": uid,
                    "label": f"ID:{uid} ({rc}评/{ar}分)",
                    "rating_count": rc,
                    "avg_rating": ar,
                    "has_als": False
                })

        return jsonify({"code": 200, "message": "success", "data": {"users": users}})
    except Exception as e:
        return jsonify({"code": 500, "message": str(e), "data": {"users": []}})

@app.route('/api/translate_title', methods=['GET'])
def api_translate_title():
    title = request.args.get("title", "").strip()
    if not title:
        return jsonify({"code": 400, "message": "缺少 title 参数", "data": None})
    cn = translate_title(title)
    return jsonify({"code": 200, "message": "success", "data": {"en": title, "cn": cn}})

@app.route('/api/batch_translate_titles', methods=['GET'])
def api_batch_translate_titles():
    raw = request.args.get("titles", "").strip()
    if not raw:
        return jsonify({"code": 400, "message": "缺少 titles 参数", "data": {}})
    titles = [t.strip() for t in raw.split("|") if t.strip()]
    result = {}
    for title in titles:
        result[title] = translate_title(title)
    return jsonify({"code": 200, "message": "success", "data": result})

@app.route('/api/translate_tag', methods=['GET'])
def api_translate_tag():
    tag = request.args.get("tag", "").strip()
    if not tag:
        return jsonify({"code": 400, "message": "缺少 tag 参数", "data": None})
    cn = translate_tag(tag)
    return jsonify({"code": 200, "message": "success", "data": {"en": tag, "cn": cn}})

@app.route('/api/reload_translations', methods=['POST', 'GET'])
def reload_translations():
    _load_translation_caches()
    return jsonify({
        "code": 200,
        "message": "翻译缓存已重新加载",
        "data": {
            "tags": len(_TAG_TRANSLATION_CACHE),
            "titles": len(_TITLE_TRANSLATION_CACHE)
        }
    })


@app.route('/static/title_map.json')
def serve_title_map():
    return jsonify(_TITLE_TRANSLATION_CACHE)


@app.route('/static/tag_map.json')
def serve_tag_map():
    return jsonify(_TAG_TRANSLATION_CACHE)


if __name__ == '__main__':
    _load_movie_profile_cache()
    _warm_recommend_cache()
    app.run(host='0.0.0.0', port=5000, debug=True)
