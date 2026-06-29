# 电影数据分析与推荐系统

本科毕业设计，基于 Flask + MySQL + SparkSQL 的电影推荐系统。

## 技术栈

- 后端：Python / Flask
- 数据库：MySQL
- 数据处理：SparkSQL
- 前端：ECharts

## 功能

- 用户登录与注册
- 电影推荐结果查询
- 数据可视化看板（评分分布、用户画像等）

## 运行方式

1. 安装依赖
   ```
   pip install -r requirements.txt
   ```

2. 配置环境变量
   ```
   MYSQL_HOST=你的数据库地址
   MYSQL_USER=数据库用户名
   MYSQL_PASSWORD=数据库密码
   MYSQL_DB=数据库名
   ```

3. 启动 Flask
   ```
   python app.py
   ```

4. 打开浏览器访问
   - 数据大屏：http://127.0.0.1:5000/dashboard
   - 推荐页面：http://127.0.0.1:5000/recommend
