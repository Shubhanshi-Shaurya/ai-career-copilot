from flask import Flask,render_template,redirect,request,session
from db import Base,engine,session_local
import models
import PyPDF2
import docx
import json
from ai import analyze_resume
import os
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, session
from flask_socketio import SocketIO, emit
from interview_module.coach import generate_question, transcribe_audio, evaluate_answer

load_dotenv()

app=Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")

socketio = SocketIO(app, cors_allowed_origins="*")
interview_sessions = {}

Base.metadata.create_all(bind=engine)

#HOME 
@app.route("/")
def home():
    if "user" in session:
        return redirect("/dashboard")
    return redirect("/login")


# sign up 
@app.route("/signup",methods=['POST','GET'])
def signup():
    db=session_local()

    if request.method=="POST":
        email=request.form.get("email")
        password=request.form.get("password")

        existing_user=db.query(models.User).filter_by(email=email).first()
        if existing_user:
            return "User already exists"

        user=models.User(email=email,password=password)
        db.add(user)
        db.commit()

        return redirect("/login")

    return render_template("signup.html")

# login
@app.route("/login",methods=['POST','GET'])
def login():
    db=session_local()

    if request.method=="POST":
        email=request.form.get("email")
        password=request.form.get("password")

        user=db.query(models.User).filter_by(email=email,password=password).first()

        if user :
            session["user"]=user.email
            return redirect("/dashboard")
        else :
            return "Invalid Credentials"

    return render_template("login.html")


# dashboard 
@app.route("/dashboard",methods=['POST','GET'])
def dashboard():
    if "user" not in session:
        return redirect("/login")

    result=None

    if request.method=='POST':
        user_goal=request.form.get("role")
        resume_text=request.form.get("resume") 

        file=request.files.get("file")

        # file handling
        if file and file.name!="":
            if file.filename.endswith(".pdf"):
                try:
                    pdf_reader=PyPDF2.PdfReader(file)
                    text=""
                    for page in pdf_reader.pages:
                        text+=page.extract_text() or ""
                    resume_text=text
                except Exception as e:
                    result={"error ":f"{e}"}
            elif file.filename.endswith(".docx"):
                try:
                    doc=docx.Document(file)
                    text=""
                    for para in doc.paragraphs:
                        text+=para.text+"\n"
                    resume_text=text
                except Exception as e:
                    result={"error ":f"{e}"}

        if resume_text and user_goal and not result:
            try:
                result=analyze_resume(resume_text,user_goal)

                db=session_local()
                user=db.query(models.User).filter_by(email=session["user"]).first()

                report=models.Reports(
                    user_id=user.id,
                    resume_text=resume_text,
                    result=json.dumps(result)
                )

                db.add(report)
                db.commit()
            except Exception as e:
                result={"error":f"ai error : {e}"}

    return render_template(
        "dashboard.html",
        user=session["user"],
        result=result
    )

 
# history
@app.route("/history")
def history():
    if "user" not in session:
        return redirect("/login")

    db=session_local()
    user=db.query(models.User).filter_by(email=session["user"]).first()

    reports=db.query(models.Reports).filter_by(user_id=user.id).all()

    past_report=[]
    for r in reports:
        try:
            past_result=json.loads(r.result)
        except Exception as e:
            past_result=[]

        past_report.append({
            "resume":r.resume_text,
            "result":past_result
        })

    return render_template("history.html",reports=past_report)

# logout 
@app.route("/logout")
def logout():
    session.pop("user",None)
    return redirect("/login")

# route for interview coach

@socketio.on("start_interview")
def handle_start(data):
    role = data.get("role", "Software Engineer")
    emit("status", {"message": "Generating first question..."})
    question = generate_question(role, [])
    interview_sessions[request.sid] = {
        "role": role,
        "current_question": question,
        "history": [{"role": "assistant", "content": question}],
    }
    emit("question", {"question": question})


@socketio.on("submit_audio")
def handle_audio(data):
    user_session = interview_sessions.get(request.sid)
    if not user_session:
        return
    emit("status", {"message": "Transcribing your answer..."})
    transcript = transcribe_audio(data["audio"])
    emit("transcript", {"transcript": transcript})

    emit("status", {"message": "Evaluating your answer..."})
    feedback = evaluate_answer(
        user_session["role"],
        user_session["current_question"],
        transcript,
    )
    user_session["history"].append({"role": "user", "content": transcript})
    user_session["history"].append({"role": "assistant", "content": feedback})
    emit("feedback", {"feedback": feedback})


@socketio.on("next_question")
def handle_next():
    user_session = interview_sessions.get(request.sid)
    if not user_session:
        return
    emit("status", {"message": "Generating next question..."})
    question = generate_question(user_session["role"], user_session["history"])
    user_session["current_question"] = question
    user_session["history"].append({"role": "assistant", "content": question})
    emit("question", {"question": question})

@app.route("/interview")
def interview():
    if "user" not in session:
        return redirect("/login")
    return render_template("interview.html", user=session["user"])

if __name__ == "__main__":
    socketio.run(app, debug=True, allow_unsafe_werkzeug=True)
