import os
import base64
import tempfile
from datetime import datetime
from flask import Flask, render_template, request
from flask_socketio import SocketIO, emit
from flask_sqlalchemy import SQLAlchemy
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

CHAT_MODEL = "openai/gpt-oss-120b"
WHISPER_MODEL = "whisper-large-v3-turbo"

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "interview-coach-secret")
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
    "DATABASE_URL", "postgresql://postgres:postgres@db:5432/interview_coach"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")


client = Groq(api_key=os.getenv("GROQ_API_KEY"))


sessions = {}



class InterviewSession(db.Model):
    __tablename__ = "interview_sessions"
    id = db.Column(db.Integer, primary_key=True)
    role = db.Column(db.String(100), nullable=False)
    question = db.Column(db.Text, nullable=False)
    answer_transcript = db.Column(db.Text, nullable=False)
    feedback = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


with app.app_context():
    db.create_all()


def generate_question(role: str, history: list) -> str:
    messages = [
        {
            "role": "system",
            "content": (
                f"You are a friendly senior hiring manager conducting a live voice interview for a {role} role. "
                "Ask one short, natural, spoken-style interview question (1 to 2 sentences max). "
                "Never use markdown, bullet points, bold text, or code blocks."
            ),
        },
        *history,
        {"role": "user", "content": "Ask the next interview question."},
    ]
    res = client.chat.completions.create(
        model=CHAT_MODEL,
        messages=messages,
        temperature=0.7,
    )
    return res.choices[0].message.content.strip()


def evaluate_answer(role: str, question: str, answer: str) -> str:
    prompt = f"""
    Role: {role}
    Question asked: {question}
    Candidate's answer: "{answer}"

    Reply directly to the candidate as a supportive human interviewer in a live conversation.
    Rules:
    - Write 3 to 4 short, natural spoken sentences ONLY.
    - Give a quick score out of 10 naturally in the first sentence (e.g., "I'd give that a 2 out of 10, and here's why...").
    - If they said "I don't know", briefly explain the core concept in simple plain English without any code.
    - STRICTLY FORBIDDEN: Do NOT use markdown tables, pipes (|), hashtags (#), asterisks (**), bullet points, or code snippets.
    """
    res = client.chat.completions.create(
        model=CHAT_MODEL,
        messages=[
            {
                "role": "system",
                "content": "You are a warm, realistic human interviewer having a spoken conversation. Never output markdown or tables.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.6,
    )
    return res.choices[0].message.content.strip()


def transcribe_audio(base64_audio: str) -> str:
    audio_bytes = base64.b64decode(base64_audio)
    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name

    try:
        with open(tmp_path, "rb") as audio_file:
            transcript = client.audio.transcriptions.create(
                file=(tmp_path, audio_file.read()),
                model=WHISPER_MODEL,
                language="en",
                response_format="text",
            )
        return transcript.strip()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)



@app.route("/")
def index():
    return render_template("index.html")


@socketio.on("connect")
def handle_connect():
    sessions[request.sid] = {"role": "", "current_question": "", "history": []}


@socketio.on("disconnect")
def handle_disconnect():
    sessions.pop(request.sid, None)



@socketio.on("start_interview")
def handle_start(data):
    role = data.get("role", "Software Engineer")
    emit("status", {"message": "Generating interview question..."})

    question = generate_question(role, [])
    sessions[request.sid] = {
        "role": role,
        "current_question": question,
        "history": [{"role": "assistant", "content": question}],
    }
    emit("question", {"question": question})



@socketio.on("submit_audio")
def handle_audio(data):
    user_session = sessions.get(request.sid)
    if not user_session:
        return

    emit("status", {"message": "Transcribing audio with Groq Whisper..."})
    transcript = transcribe_audio(data["audio"])
    emit("transcript", {"transcript": transcript})

    emit("status", {"message": "Evaluating your answer..."})
    role = user_session["role"]
    question = user_session["current_question"]
    feedback = evaluate_answer(role, question, transcript)

    user_session["history"].append({"role": "user", "content": transcript})

    
    record = InterviewSession(
        role=role,
        question=question,
        answer_transcript=transcript,
        feedback=feedback,
    )
    db.session.add(record)
    db.session.commit()

    emit("feedback", {"feedback": feedback})


@socketio.on("next_question")
def handle_next():
    user_session = sessions.get(request.sid)
    if not user_session:
        return

    emit("status", {"message": "Generating next question..."})
    question = generate_question(user_session["role"], user_session["history"])
    user_session["current_question"] = question
    user_session["history"].append({"role": "assistant", "content": question})
    emit("question", {"question": question})


if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=True, use_reloader=False)