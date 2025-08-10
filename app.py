from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_pymongo import PyMongo
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
from bson.objectid import ObjectId
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
import os
from dotenv import load_dotenv
import pdfkit
from apscheduler.schedulers.background import BackgroundScheduler
import uuid

# Load environment variables
load_dotenv()

# Initialize Flask app
app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY')

# MongoDB configuration
app.config["MONGO_URI"] = "mongodb://localhost:27017/student_certification"
mongo = PyMongo(app)

# Email configuration
SMTP_SERVER = os.getenv('SMTP_SERVER')
SMTP_PORT = int(os.getenv('SMTP_PORT'))
EMAIL_ADDRESS = os.getenv('EMAIL_ADDRESS')
EMAIL_PASSWORD = os.getenv('EMAIL_PASSWORD')

# PDF configuration (update path to your wkhtmltopdf installation)
PDF_CONFIG = pdfkit.configuration(wkhtmltopdf=r'C:/Program Files/wkhtmltopdf/bin/wkhtmltopdf.exe')

# Predefined courses
PREDEFINED_COURSES = [
    {"name": "Python Fullstack", "duration_days": 90, "description": "Complete Python fullstack development course"},
    {"name": "Java Fullstack", "duration_days": 90, "description": "Complete Java fullstack development course"},
    {"name": "Data Science", "duration_days": 60, "description": "Data Science fundamentals and applications"},
    {"name": "Machine Learning", "duration_days": 75, "description": "Machine Learning algorithms and implementations"},
    {"name": "Artificial Intelligence", "duration_days": 90, "description": "AI concepts and practical applications"},
    {"name": "AWS Cloud", "duration_days": 60, "description": "Amazon Web Services cloud computing"},
    {"name": "Power BI", "duration_days": 30, "description": "Business intelligence and data visualization"},
    {"name": "MERN Stack", "duration_days": 75, "description": "MongoDB, Express, React, and Node.js fullstack"}
]

def initialize_courses():
    """Initialize predefined courses if they don't exist"""
    for course in PREDEFINED_COURSES:
        if not mongo.db.courses.find_one({'name': course['name']}):
            mongo.db.courses.insert_one(course)

# ==============================================
# Certificate Generation Functions
# ==============================================

def generate_certificate_pdf(student_name, course_name, completion_date, certificate_id):
    """Generate PDF certificate from template"""
    html = render_template('certificate.html',
                         student_name=student_name,
                         course_name=course_name,
                         completion_date=completion_date,
                         certificate_id=certificate_id)
    
    options = {
        'page-size': 'A4',
        'margin-top': '0mm',
        'margin-right': '0mm',
        'margin-bottom': '0mm',
        'margin-left': '0mm',
        'encoding': 'UTF-8',
    }
    
    try:
        pdf = pdfkit.from_string(html, False, options=options, configuration=PDF_CONFIG)
        return pdf
    except Exception as e:
        print(f"Error generating PDF: {e}")
        return None

def send_certificate_email(student_email, student_name, course_name, pdf_data):
    """Send certificate email with PDF attachment"""
    try:
        msg = MIMEMultipart()
        msg['From'] = EMAIL_ADDRESS
        msg['To'] = student_email
        msg['Subject'] = f"Course Completion Certificate - {course_name}"
        
        body = f"""
        Dear {student_name},
        
        Congratulations on successfully completing the {course_name} course!
        Please find your certificate attached to this email.
        
        Certificate Details:
        - Course: {course_name}
        - Issued on: {datetime.utcnow().strftime('%Y-%m-%d')}
        
        Best regards,
        The Certification Team
        """
        msg.attach(MIMEText(body, 'plain'))
        
        # Attach PDF
        attachment = MIMEApplication(pdf_data, _subtype="pdf")
        attachment.add_header('Content-Disposition', 'attachment', 
                            filename=f"Certificate_{course_name.replace(' ', '_')}.pdf")
        msg.attach(attachment)
        
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()
            server.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
            server.send_message(msg)
        return True
    except Exception as e:
        print(f"Error sending email: {e}")
        return False

def check_and_issue_certificates():
    """Check for completed courses and issue certificates"""
    with app.app_context():
        completed_enrollments = mongo.db.enrollments.find({
            'end_date': {'$lte': datetime.utcnow()},
            'certificate_issued': False
        })
        
        for enrollment in completed_enrollments:
            student = mongo.db.users.find_one({'_id': enrollment['student_id']})
            course = mongo.db.courses.find_one({'_id': enrollment['course_id']})
            
            if student and course:
                # Generate certificate
                completion_date = enrollment['end_date'].strftime('%B %d, %Y')
                certificate_id = f"CID-{str(uuid.uuid4())[:8].upper()}"
                
                pdf_data = generate_certificate_pdf(
                    student['name'],
                    course['name'],
                    completion_date,
                    certificate_id
                )
                
                if pdf_data:
                    # Send email with certificate
                    email_sent = send_certificate_email(
                        student['email'],
                        student['name'],
                        course['name'],
                        pdf_data
                    )
                    
                    if email_sent:
                        # Update enrollment record
                        mongo.db.enrollments.update_one(
                            {'_id': enrollment['_id']},
                            {'$set': {
                                'certificate_issued': True,
                                'certificate_id': certificate_id,
                                'certificate_sent_at': datetime.utcnow()
                            }}
                        )
                        print(f"Certificate sent to {student['email']}")
                    else:
                        print(f"Failed to send certificate to {student['email']}")
                else:
                    print(f"Failed to generate certificate for {student['email']}")

# Schedule certificate checks
scheduler = BackgroundScheduler()
scheduler.add_job(
    func=check_and_issue_certificates,
    trigger='interval',
    hours=1  # Check every hour
)
scheduler.start()

# ==============================================
# Flask Routes
# ==============================================

@app.route('/')
def home():
    if 'user_id' in session:
        if session['role'] == 'admin':
            return redirect(url_for('admin_dashboard'))
        else:
            return redirect(url_for('student_dashboard'))
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name')
        email = request.form.get('email')
        password = request.form.get('password')
        role = request.form.get('role', 'student')
        
        if mongo.db.users.find_one({'email': email}):
            flash('Email already registered', 'danger')
            return redirect(url_for('register'))
        
        user = {
            'name': name,
            'email': email,
            'password': generate_password_hash(password),
            'role': role,
            'created_at': datetime.utcnow()
        }
        mongo.db.users.insert_one(user)
        
        flash('Registration successful. Please login.', 'success')
        return redirect(url_for('login'))
    
    return render_template('auth/register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        
        user = mongo.db.users.find_one({'email': email})
        
        if user and check_password_hash(user['password'], password):
            session['user_id'] = str(user['_id'])
            session['name'] = user['name']
            session['email'] = user['email']
            session['role'] = user['role']
            
            if user['role'] == 'admin':
                return redirect(url_for('admin_dashboard'))
            else:
                return redirect(url_for('student_dashboard'))
        else:
            flash('Invalid email or password', 'danger')
    
    return render_template('auth/login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/admin/dashboard')
def admin_dashboard():
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect(url_for('login'))
    
    current_time = datetime.utcnow()
    students = list(mongo.db.users.find({'role': 'student'}))
    courses = list(mongo.db.courses.find())
    
    enrollments = list(mongo.db.enrollments.aggregate([
        {'$lookup': {'from': 'users', 'localField': 'student_id', 'foreignField': '_id', 'as': 'student'}},
        {'$lookup': {'from': 'courses', 'localField': 'course_id', 'foreignField': '_id', 'as': 'course'}},
        {'$unwind': '$student'},
        {'$unwind': '$course'},
        {'$addFields': {
            'status': {'$cond': [{'$gt': ['$end_date', current_time]}, 'Active', 'Completed']},
            'days_remaining': {'$cond': [{'$gt': ['$end_date', current_time]}, 
                                        {'$divide': [{'$subtract': ['$end_date', current_time]}, 86400000]}, 
                                        None]}
        }},
        {'$sort': {'end_date': -1}}
    ]))
    
    feedbacks = list(mongo.db.feedbacks.aggregate([
        {'$lookup': {'from': 'users', 'localField': 'student_id', 'foreignField': '_id', 'as': 'student'}},
        {'$lookup': {'from': 'courses', 'localField': 'course_id', 'foreignField': '_id', 'as': 'course'}},
        {'$unwind': '$student'},
        {'$unwind': '$course'},
        {'$sort': {'created_at': -1}}
    ]))
    
    return render_template('admin/dashboard.html', 
                         students=students, 
                         courses=courses, 
                         enrollments=enrollments,
                         feedbacks=feedbacks,
                         current_time=current_time)

@app.route('/admin/student/<student_id>/edit', methods=['GET', 'POST'])
def edit_student(student_id):
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect(url_for('login'))
    
    student = mongo.db.users.find_one({'_id': ObjectId(student_id)})
    
    if request.method == 'POST':
        name = request.form.get('name')
        email = request.form.get('email')
        
        mongo.db.users.update_one(
            {'_id': ObjectId(student_id)},
            {'$set': {'name': name, 'email': email}}
        )
        
        flash('Student updated successfully', 'success')
        return redirect(url_for('admin_dashboard'))
    
    return render_template('admin/edit_student.html', student=student)

@app.route('/admin/student/<student_id>/delete', methods=['POST'])
def delete_student(student_id):
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect(url_for('login'))
    
    mongo.db.users.delete_one({'_id': ObjectId(student_id)})
    mongo.db.enrollments.delete_many({'student_id': ObjectId(student_id)})
    mongo.db.feedbacks.delete_many({'student_id': ObjectId(student_id)})
    
    flash('Student deleted successfully', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/course/add', methods=['POST'])
def add_course():
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect(url_for('login'))
    
    name = request.form.get('name')
    description = request.form.get('description')
    duration_days = int(request.form.get('duration_days', 30))
    
    course = {
        'name': name,
        'description': description,
        'duration_days': duration_days,
        'created_at': datetime.utcnow()
    }
    
    mongo.db.courses.insert_one(course)
    flash('Course added successfully', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/course/<course_id>/edit', methods=['GET', 'POST'])
def edit_course(course_id):
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect(url_for('login'))
    
    course = mongo.db.courses.find_one({'_id': ObjectId(course_id)})
    
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        duration_days = int(request.form.get('duration_days', 30))
        
        mongo.db.courses.update_one(
            {'_id': ObjectId(course_id)},
            {'$set': {
                'name': name,
                'description': description,
                'duration_days': duration_days
            }}
        )
        
        flash('Course updated successfully', 'success')
        return redirect(url_for('admin_dashboard'))
    
    return render_template('admin/edit_course.html', course=course)

@app.route('/admin/course/<course_id>/delete', methods=['POST'])
def delete_course(course_id):
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect(url_for('login'))
    
    mongo.db.courses.delete_one({'_id': ObjectId(course_id)})
    mongo.db.enrollments.delete_many({'course_id': ObjectId(course_id)})
    mongo.db.feedbacks.delete_many({'course_id': ObjectId(course_id)})
    
    flash('Course deleted successfully', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/student/dashboard')
def student_dashboard():
    if 'user_id' not in session or session['role'] != 'student':
        return redirect(url_for('login'))
    
    student_id = ObjectId(session['user_id'])
    current_time = datetime.utcnow()
    
    enrollments = list(mongo.db.enrollments.aggregate([
        {'$match': {'student_id': student_id}},
        {'$lookup': {'from': 'courses', 'localField': 'course_id', 'foreignField': '_id', 'as': 'course'}},
        {'$unwind': '$course'},
        {'$sort': {'end_date': -1}}
    ]))
    
    active_courses = [e for e in enrollments if e['end_date'] > current_time]
    completed_courses = [e for e in enrollments if e['end_date'] <= current_time]
    
    return render_template('student/dashboard.html', 
                         active_courses=active_courses,
                         completed_courses=completed_courses,
                         current_time=current_time)

@app.route('/student/enroll', methods=['GET', 'POST'])
def enroll_course():
    if 'user_id' not in session or session['role'] != 'student':
        return redirect(url_for('login'))
    
    if request.method == 'POST':
        course_id = request.form.get('course_id')
        start_date_str = request.form.get('start_date')
        
        try:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        except ValueError:
            flash('Invalid date format', 'danger')
            return redirect(url_for('enroll_course'))
        
        course = mongo.db.courses.find_one({'_id': ObjectId(course_id)})
        if not course:
            flash('Course not found', 'danger')
            return redirect(url_for('enroll_course'))
        
        end_date = start_date + timedelta(days=course['duration_days'])
        
        enrollment = {
            'student_id': ObjectId(session['user_id']),
            'course_id': ObjectId(course_id),
            'start_date': start_date,
            'end_date': end_date,
            'certificate_issued': False,
            'enrolled_at': datetime.utcnow()
        }
        
        existing = mongo.db.enrollments.find_one({
            'student_id': ObjectId(session['user_id']),
            'course_id': ObjectId(course_id)
        })
        
        if existing:
            flash('You are already enrolled in this course', 'warning')
        else:
            mongo.db.enrollments.insert_one(enrollment)
            flash('Successfully enrolled in the course', 'success')
        
        return redirect(url_for('student_dashboard'))
    
    courses = list(mongo.db.courses.find())
    return render_template('student/enroll.html', courses=courses)

@app.route('/student/certificates')
def view_certificates():
    if 'user_id' not in session or session['role'] != 'student':
        return redirect(url_for('login'))
    
    student_id = ObjectId(session['user_id'])
    
    certificates = list(mongo.db.enrollments.aggregate([
        {'$match': {
            'student_id': student_id,
            'end_date': {'$lte': datetime.utcnow()},
            'certificate_issued': True
        }},
        {'$lookup': {'from': 'courses', 'localField': 'course_id', 'foreignField': '_id', 'as': 'course'}},
        {'$unwind': '$course'},
        {'$sort': {'end_date': -1}}
    ]))
    
    return render_template('student/certificates.html', certificates=certificates)

@app.route('/student/feedback/<enrollment_id>', methods=['GET', 'POST'])
def submit_feedback(enrollment_id):
    if 'user_id' not in session or session['role'] != 'student':
        return redirect(url_for('login'))
    
    enrollment = mongo.db.enrollments.find_one({'_id': ObjectId(enrollment_id)})
    
    if not enrollment or enrollment['student_id'] != ObjectId(session['user_id']):
        flash('Invalid enrollment', 'danger')
        return redirect(url_for('student_dashboard'))
    
    if request.method == 'POST':
        rating = int(request.form.get('rating'))
        comments = request.form.get('comments')
        
        feedback = {
            'student_id': ObjectId(session['user_id']),
            'course_id': enrollment['course_id'],
            'enrollment_id': ObjectId(enrollment_id),
            'rating': rating,
            'comments': comments,
            'created_at': datetime.utcnow()
        }
        
        mongo.db.feedbacks.insert_one(feedback)
        flash('Thank you for your feedback!', 'success')
        return redirect(url_for('student_dashboard'))
    
    course = mongo.db.courses.find_one({'_id': enrollment['course_id']})
    return render_template('student/feedback.html', enrollment=enrollment, course=course)

@app.context_processor
def inject_datetime():
    return {
        'datetime': datetime,
        'current_time': datetime.utcnow()
    }

if __name__ == '__main__':
    with app.app_context():
        initialize_courses()
    app.run(debug=True)