import os
import json
from werkzeug.utils import secure_filename
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
import firebase_admin
from firebase_admin import credentials, firestore, auth  # ضفنا auth هنا
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'super_save_secret_key_2025'

# إعداد مجلد الصور
UPLOAD_FOLDER = 'static/uploads'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
if not os.path.exists(UPLOAD_FOLDER): os.makedirs(UPLOAD_FOLDER)

# --- إعدادات Firebase ---
if not firebase_admin._apps:
    cred = credentials.Certificate("firebase_key.json")
    firebase_admin.initialize_app(cred)

db = firestore.client()

# --- دالة مساعدة للمنتجات ---
def init_demo_products():
    try:
        products_ref = db.collection('products')
        docs = products_ref.limit(1).stream()
        if not any(docs):
            db.collection('products').add({'name': 'Eco Bottle', 'price': 50, 'image': 'bottle.jpg'})
            db.collection('products').add({'name': 'Recycled T-Shirt', 'price': 100, 'image': 'tshirt.jpg'})
    except Exception as e:
        print(f"Error initializing products: {e}")

# --- Routes ---

@app.route('/')
def splash(): return render_template('splash.html')

@app.route('/onboarding')
def onboarding(): return render_template('onboarding.html')

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        fname, lname = request.form['first_name'], request.form['last_name']
        email = request.form['email']
        password = request.form['password']
        phone = request.form['phone']
        country = request.form.get('country_code', 'EG')
        lat, lng = request.form['lat'], request.form['lng']
        
        file = request.files['profile_pic']
        filename = secure_filename(file.filename) if file else None
        if filename: file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
        
        try:
            users_ref = db.collection('users')
            # التأكد من عدم تكرار الإيميل
            if any(users_ref.where('email', '==', email).stream()):
                flash('Email already exists!')
                return redirect(url_for('signup'))

            new_user = {
                'first_name': fname, 'last_name': lname, 'email': email, 
                'password': password, 'phone': phone, 'country': country, 
                'latitude': lat, 'longitude': lng, 
                'profile_pic': filename if filename else 'logo.png',
                'points': 0, 'role': 'user', 'created_at': datetime.now()
            }
            update_time, user_ref = db.collection('users').add(new_user)
            
            session['user_id'] = user_ref.id
            session['role'] = 'user'
            session['name'] = f"{fname} {lname}"
            session['pic'] = new_user['profile_pic']
            return redirect(url_for('dashboard'))
        except Exception as e:
            print(f"Signup Error: {e}")
            flash('Error creating account.')
            return redirect(url_for('signup'))
    return render_template('signup.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    # Login العادي (ايميل وباسورد)
    if request.method == 'POST':
        # لاحظ هنا بنستقبل JSON لو الطلب جاي من الجافا سكريبت، أو Form لو جاي عادي
        if request.is_json:
            # ده عشان لو حبيت تطور اللوجين العادي يبقى AJAX برضه مستقبلاً
            data = request.json
            return jsonify({'status': 'error', 'message': 'Use standard form submission for email/pass'})
        
        email = request.form['email'].strip()
        password = request.form['password']
        
        users = db.collection('users').where('email', '==', email).where('password', '==', password).stream()
        user_doc = next(users, None)
        
        if user_doc:
            data = user_doc.to_dict()
            session['user_id'] = user_doc.id
            session['role'] = data.get('role', 'user')
            session['name'] = f"{data.get('first_name')} {data.get('last_name')}"
            session['pic'] = data.get('profile_pic', 'logo.png')
            session['phone'] = data.get('phone', '')
            
            if session['role'] == 'admin': return redirect(url_for('admin'))
            return redirect(url_for('dashboard'))
        flash('Invalid Email or Password!')
    return render_template('login.html')

# --- 🔥 Google Login Route (المهم جداً) ---
@app.route('/google_login', methods=['POST'])
def google_login():
    try:
        data = request.json
        id_token = data.get('token')
        
        # 1. التحقق من التوكن مع جوجل
        decoded_token = auth.verify_id_token(id_token)
        uid = decoded_token['uid']
        email = decoded_token['email']
        name = decoded_token.get('name', 'User')
        picture = decoded_token.get('picture', 'logo.png')
        
        # 2. البحث عن المستخدم أو إنشاؤه
        user_ref = db.collection('users').document(uid)
        user_doc = user_ref.get()
        
        if not user_doc.exists:
            # يوزر جديد
            names = name.split(' ')
            fname = names[0]
            lname = names[1] if len(names) > 1 else ''
            
            user_data = {
                'first_name': fname, 'last_name': lname, 'email': email,
                'phone': '', 'country': 'EG', 'profile_pic': picture,
                'points': 50, 'role': 'user', 'auth_method': 'google',
                'created_at': datetime.now()
            }
            user_ref.set(user_data)
        else:
            user_data = user_doc.to_dict()
            
        # 3. تسجيل الدخول (Session)
        session['user_id'] = uid
        session['role'] = user_data.get('role', 'user')
        session['name'] = f"{user_data.get('first_name', 'User')} {user_data.get('last_name', '')}"
        session['pic'] = user_data.get('profile_pic', 'logo.png')
        session['phone'] = user_data.get('phone', '')

        return jsonify({'status': 'success', 'redirect': url_for('dashboard')})
        
    except Exception as e:
        print(f"Google Auth Error: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 400

@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session: return redirect(url_for('login'))
    init_demo_products()
    
    user_ref = db.collection('users').document(session['user_id'])
    user = user_ref.get()
    if user.exists:
        data = user.to_dict()
        return render_template('dashboard.html', name=session['name'], points=data.get('points', 0), pic=data.get('profile_pic', 'logo.png'))
    return redirect(url_for('logout'))

# ... باقي المسارات (Pickup, Store, Admin, Chat) زي ما هي ...
# (اختصاراً للمساحة، لو محتاجهم تاني قول لي، بس هما موجودين في آخر نسخة عندك)

@app.route('/pickup', methods=['GET', 'POST'])
def pickup():
    if request.method == 'POST':
        db.collection('orders').add({
            'user_id': session['user_id'], 'user_name': session['name'],
            'phone': request.form['phone'], 'address': request.form['address'],
            'date': request.form['date'], 'time': request.form['time'],
            'status': 'Pending', 'created_at': datetime.now()
        })
        flash('Pickup Requested Successfully! 🚚')
        return redirect(url_for('dashboard'))
    return render_template('pickup.html', phone=session.get('phone', ''))

@app.route('/store')
def store():
    products = []
    docs = db.collection('products').stream()
    for doc in docs:
        p = doc.to_dict(); p['id'] = doc.id; products.append(p)
    user = db.collection('users').document(session['user_id']).get().to_dict()
    return render_template('store.html', products=products, user_points=user.get('points', 0))

@app.route('/buy/<p_id>')
def buy(p_id):
    product = db.collection('products').document(p_id).get()
    user_ref = db.collection('users').document(session['user_id'])
    user = user_ref.get()
    if product.exists and user.exists:
        price = product.to_dict()['price']
        if user.to_dict().get('points', 0) >= price:
            user_ref.update({'points': firestore.Increment(-price)})
            flash('Purchase Successful! 🎉')
        else: flash('Not enough points! 😢')
    return redirect(url_for('store'))

# --- Admin ---
@app.route('/admin')
def admin():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    orders = []
    docs = db.collection('orders').order_by('created_at', direction=firestore.Query.DESCENDING).stream()
    for doc in docs:
        o = doc.to_dict(); o['id'] = doc.id; orders.append(o)
    return render_template('admin.html', orders=orders)

@app.route('/update_order/<oid>/<status>')
def update_order(oid, status):
    if session.get('role') != 'admin': return redirect(url_for('login'))
    db.collection('orders').document(oid).update({'status': status})
    return redirect(url_for('admin'))

@app.route('/api/check_status')
def check_status():
    if 'user_id' not in session: return jsonify({})
    try:
        query = db.collection('orders').where('user_id', '==', session['user_id']).order_by('created_at', direction=firestore.Query.DESCENDING).limit(1).stream()
        status = next(query).to_dict().get('status')
    except: status = "None"
    return jsonify({'status': status})

# --- Chat ---
@app.route('/chat')
def chat():
    if session.get('role') == 'admin': return redirect(url_for('admin_chat_list'))
    return render_template('chat.html', partner_id="SUPPORT", partner_name="Support Team 🎧")

@app.route('/admin_chat_list')
def admin_chat_list():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    users = [dict(id=doc.id, **doc.to_dict()) for doc in db.collection('users').stream() if doc.to_dict().get('role') != 'admin']
    return render_template('admin_chat_list.html', users=users)

@app.route('/admin_chat/<user_id>')
def admin_chat(user_id):
    if session.get('role') != 'admin': return redirect(url_for('login'))
    u = db.collection('users').document(user_id).get().to_dict()
    return render_template('chat.html', partner_id=user_id, partner_name=f"{u.get('first_name')} {u.get('last_name')}")

@app.route('/api/send_msg', methods=['POST'])
def send_msg():
    data = request.json
    sender, receiver = session.get('user_id'), data.get('receiver_id')
    if receiver == "SUPPORT" and session.get('role') != 'admin': receiver = "SUPPORT" # User -> Support
    db.collection('messages').add({'sender_id': sender, 'receiver_id': receiver, 'message': data.get('message'), 'timestamp': datetime.now()})
    return jsonify({'status': 'sent'})

@app.route('/api/get_msgs/<partner_id>')
def get_msgs(partner_id):
    my_id, role = session.get('user_id'), session.get('role')
    other = "SUPPORT" if role == 'user' else partner_id
    msgs = []
    # تبسيطاً، بنجيب كل الرسائل ونفلتر (الأفضل استخدام Index في فايربيز للفلترة)
    for doc in db.collection('messages').order_by('timestamp').stream():
        m = doc.to_dict()
        s, r = m.get('sender_id'), m.get('receiver_id')
        if (s == my_id and r == other) or (s == other and r == my_id) or \
           (role == 'admin' and ((s==partner_id and r=="SUPPORT") or (s==my_id and r==partner_id))):
            type_msg = 'sent' if s == my_id else 'received'
            msgs.append({'text': m['message'], 'type': type_msg, 'time': m['timestamp'].strftime('%I:%M %p')})
    return jsonify(msgs)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)