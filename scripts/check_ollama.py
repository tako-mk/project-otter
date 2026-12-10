"""Check real generation from this host using synthetic learning data only."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.learning_config import LearningConfig
from app.services.ollama_learning import OllamaLearningService, LearningGenerationError


def main():
    config = LearningConfig.load()
    if not config.configured:
        print("FAIL: Ollama設定の形式を確認してください。接続先・モデル・認証情報は表示しません。", flush=True)
        return 1
    end = datetime.now(timezone(timedelta(hours=9)))
    context = {
        "period": {"start": (end-timedelta(days=28)).isoformat(), "end": end.isoformat()},
        "metrics": [{"subject_id": 900001, "subject_name": "数学（架空）", "assignments": 5,
            "submitted": 4, "late_submissions": 1, "due_completion_rate": 80,
            "average_released_score_rate": 75, "graded_assignments": 2,
            "comparison_students": 5, "peer_completion_rate": 90}],
        "evidence": [
            {"id": "assignment:900001", "subject_id": 900001, "subject_name": "数学（架空）",
             "title": "一次方程式（テスト用）", "submission_content": "3x+5=20から3x=15、x=5。文章題で何をxとするか迷った。",
             "released_feedback": "計算は正確。文章題は条件を図に整理しましょう。"},
            {"id": "post:900001", "subject_id": 900001, "subject_name": "数学（架空）",
             "title": "架空の学習メモ", "role": "self", "content": "毎日10分復習し、未知数を決める練習をしたいです。"}],
        "coverage": {"note": "接続確認用の架空データのみ。実在の生徒の記録ではありません。"},
    }
    print("Ollamaへ架空の学習記録を送って生成しています…", flush=True)
    started = time.monotonic()
    try:
        result = OllamaLearningService(config).generate(context)
    except LearningGenerationError as error:
        print("FAIL:", str(error), flush=True)
        return 1
    print("PASS: このホストから生成・JSON形式・根拠IDを検証できました（約" + str(round(time.monotonic()-started, 1)) + "秒）。", flush=True)
    print(result.summary, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
