import os
from groq import Groq
from dotenv import load_dotenv
import pandas as pd
from sqlalchemy import create_engine, text

load_dotenv() 

API_KEY = os.getenv("GROQ_API_KEY")
username = os.getenv("DB_USERNAME")
password = os.getenv("DB_PASSWORD")
host = os.getenv("DB_HOST")
port = os.getenv("DB_PORT")
database = os.getenv("DB_NAME")

client = Groq(api_key=API_KEY)
engine = create_engine(
    f"mysql+pymysql://{username}:{password}@{host}:{port}/{database}"
)

def run_query(query):
    with engine.connect() as conn:
        df = pd.read_sql(text(query), conn)
    return df

def is_safe_select(sql):
    s = sql.lower().strip()
    banned = ["insert ", "update ", "delete ", "drop ", "alter ", "truncate ", "create ", "replace "]
    return s.startswith("select") and not any(word in s for word in banned)

def get_schema():
    schema_text = f"Database: {database}\n\nTables:\n"
    with engine.connect() as conn:
        tables = conn.execute(text("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = :db
            ORDER BY table_name
        """), {"db": database}).fetchall()

        for (table_name,) in tables:
            columns = conn.execute(text("""
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = :db AND table_name = :table
                ORDER BY ordinal_position
            """), {"db": database, "table": table_name}).fetchall()

            col_names = ", ".join(col[0] for col in columns)
            schema_text += f"{table_name}({col_names})\n"

        schema_text += "\nRelations:\n"
        fks = conn.execute(text("""
            SELECT
                table_name,
                column_name,
                referenced_table_name,
                referenced_column_name
            FROM information_schema.key_column_usage
            WHERE table_schema = :db
              AND referenced_table_name IS NOT NULL
            ORDER BY table_name, column_name
        """), {"db": database}).fetchall()

        for row in fks:
            schema_text += f"{row[0]}.{row[1]} -> {row[2]}.{row[3]}\n"

    return schema_text

def generate_sql(user_text, schema_text):
    completion = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {
                "role": "system",
                "content": (
                    "Ты помощник по SQL для MySQL. "
"Преобразуй запрос пользователя в ОДИН корректный SQL SELECT запрос. "
"Возвращай только SQL без пояснений. "
"Используй только реальные таблицы и поля из схемы ниже. "
"Никогда не придумывай колонки. "
"Если в orders нет total_amount, считай выручку через payments.amount. "
"Для связи country с revenue используй customers -> orders -> payments. "
                    f"{schema_text}"
                )
            },
            {
                "role": "user",
                "content": user_text
            }
        ]
    )

    sql_query = completion.choices[0].message.content.strip()
    sql_query = sql_query.replace("```sql", "").replace("```", "").strip()
    return sql_query

print("Введи вопрос. Для выхода: exit")

while True:
    user_text = input("\nЗапрос: ").strip()

    if user_text.lower() == "exit":
        print("Выход.")
        break

    try:
        schema_text = get_schema()

        sql_query = generate_sql(user_text, schema_text)

        print("\nSQL:")
        print(sql_query)

        if not is_safe_select(sql_query):
            print("\nОшибка: модель вернула небезопасный или не-SELECT запрос.")
            continue

        df = run_query(sql_query)

        print("\nРезультат:")
        if df.empty:
            print("Пустой результат.")
        else:
            print(df.head(20).to_string(index=False))

    except Exception as e:
        print("\nОшибка:", e)