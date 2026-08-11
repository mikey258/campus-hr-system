from flask import Flask, render_template, request, redirect, url_for, flash, session, send_file
import sqlite3
from datetime import datetime
import webbrowser
import threading
import xlwt
from io import BytesIO
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "admin123456"

# 初始化数据库
def init_db():
    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS employees (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        gender TEXT,
        age INTEGER,
        phone TEXT,
        dept TEXT,
        position TEXT,
        base_salary REAL DEFAULT 0,
        entry_time TEXT,
        status TEXT DEFAULT '在职'
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password TEXT,
        name TEXT,
        role TEXT,
        dept TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS checkin (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT,
        name TEXT,
        dept TEXT,
        time TEXT,
        status TEXT DEFAULT '正常',
        comment TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS performance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT,
        name TEXT,
        dept TEXT,
        score TEXT,
        comment TEXT,
        time TEXT
    )''')
    # 工资表
    c.execute('''CREATE TABLE IF NOT EXISTS salary (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        dept TEXT,
        month TEXT,
        base_salary REAL,
        deduction REAL,
        bonus REAL,
        final_salary REAL,
        create_time TEXT
    )''')

    # 招聘表
    c.execute('''CREATE TABLE IF NOT EXISTS recruitment (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job TEXT,
        dept TEXT,
        num INTEGER,
        requirement TEXT,
        status TEXT DEFAULT '招聘中',
        create_time TEXT
    )''')

    hashed_password = generate_password_hash("123456")
    try:
        c.execute("INSERT INTO users (id, username, password, name, role, dept) VALUES (?,?,?,?,?,?)",
            (1, "admin", hashed_password, "系统管理员", "admin", "全院"))
    except sqlite3.IntegrityError:
        pass
    conn.commit()
    conn.close()

# 登录
@app.route('/')
def index():
    return render_template('login.html')

# 注册
@app.route('/register', methods=['GET','POST'])
def register():
    if request.method == 'GET':
        return render_template('register.html')
    username = request.form.get('username')
    password = request.form.get('password')
    name     = request.form.get('name')
    emp_id   = request.form.get('emp_id')
    if not username or not password or not name or not emp_id:
        flash("必填项不能为空")
        return redirect('/register')
    hashed_password = generate_password_hash(password)
    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    c.execute('SELECT name, dept FROM employees WHERE id=?', (emp_id,))
    employee = c.fetchone()

    if not employee:
        flash("员工ID不存在")
        conn.close()
        return redirect('/register')

    real_name = employee[0]
    dept = employee[1]

    if real_name != name:
        flash("员工姓名与管理员录入的信息不一致")
        conn.close()
        return redirect('/register')

    try:
        c.execute('''INSERT INTO users (username,password,name,role,dept)
                     VALUES (?,?,?,?,?)''',
                  (username, hashed_password, name, 'user', dept))
        conn.commit()
        flash("注册成功，请登录")
        return redirect('/')
    except sqlite3.IntegrityError:
        flash("用户名已存在")
        return redirect('/register')
    finally:
        conn.close()

#登录验证
@app.route('/login', methods=['POST'])
def login():
    username = request.form.get('username')
    password = request.form.get('password')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE username=?", (username,))
    user = c.fetchone()
    conn.close()
    if user and check_password_hash(user[2], password):
        session['login'] = True
        session['username'] = user[1]
        session['name'] = user[3]
        session['role'] = user[4]
        session['dept'] = user[5]
        return redirect('/dashboard')
    else:
        flash("账号或密码错误")
        return redirect('/')

#退出
@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

# 首页
@app.route('/dashboard')
def dashboard():
    if not session.get("login"):
        return redirect('/')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM employees")
    total_emp = c.fetchone()[0]
    today = datetime.now().strftime("%Y-%m-%d")
    c.execute("SELECT COUNT(DISTINCT username) FROM checkin WHERE DATE(time) = ?", (today,))
    today_checkin = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM checkin")
    total_checkin = c.fetchone()[0]
    conn.close()
    return render_template('dashboard.html',
                           total_emp=total_emp,
                           today_checkin=today_checkin,
                           total_checkin=total_checkin)


# 员工管理
@app.route('/employees')
def employees():
    if not session.get("login"):
        return redirect('/')
    search = request.args.get('search', '').strip()
    role = session.get("role")
    user_dept = session.get("dept")

    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    if role == "admin" or user_dept == "人事部":
        if search:
            c.execute("SELECT * FROM employees WHERE name LIKE ?", (f'%{search}%',))
        else:
            c.execute("SELECT * FROM employees")

    elif role == "dept_admin":
        if search:
            c.execute("SELECT * FROM employees WHERE dept = ? AND name LIKE ?", (user_dept, f'%{search}%'))
        else:
            c.execute("SELECT * FROM employees WHERE dept = ?", (user_dept,))

    else:
        flash("无权限")
        conn.close()
        return redirect('/dashboard')

    emps = c.fetchall()
    conn.close()
    return render_template('employees.html', employees=emps)

@app.route('/add', methods=['POST'])
def add():
    if not session.get("login"):
        return redirect('/')
    role = session.get("role")
    user_dept = session.get("dept")

    if role not in ["admin", "dept_admin"] and user_dept != "人事部":
        flash("无权限")
        return redirect('/dashboard')

    name = request.form.get('name')
    gender = request.form.get('gender')
    dept = request.form.get('dept')
    phone = request.form.get('phone')
    position = request.form.get('position')
    status = request.form.get('status')

    if role == "dept_admin" and dept != user_dept:
        flash("只能添加本部门员工")
        return redirect('/employees')

    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("INSERT INTO employees (name,gender,dept,phone,position,status) VALUES (?,?,?,?,?,?)",
              (name, gender, dept, phone, position, status))
    conn.commit()
    conn.close()
    flash("添加成功")
    return redirect('/employees')

#编辑员工
@app.route('/edit/<int:id>')
def edit(id):
    if not session.get("login"):
        return redirect('/')

    role = session.get("role")
    user_dept = session.get("dept")

    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT dept FROM employees WHERE id=?", (id,))
    emp = c.fetchone()
    if not emp:
        conn.close()
        flash("无此员工")
        return redirect('/employees')
    emp_dept = emp[0]

    if user_dept == "人事部":
        pass
    else:
        if role == "user":
            conn.close()
            flash("无权限")
            return redirect('/dashboard')
        if role == "dept_admin" and emp_dept != user_dept:
            conn.close()
            flash("只能管理本部门员工")
            return redirect('/employees')

    c.execute("SELECT * FROM employees WHERE id=?", (id,))
    emp_info = c.fetchone()
    conn.close()
    return render_template('edit.html', emp=emp_info)

# 修改员工信息
@app.route('/update/<int:id>', methods=['POST'])
def update(id):
    if not session.get("login"):
        return redirect('/')

    role = session.get("role")
    user_dept = session.get("dept")

    if user_dept == "人事部":
        pass
    else:
        if role == "user":
            flash("无权限")
            return redirect('/dashboard')

    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT dept FROM employees WHERE id=?", (id,))
    emp = c.fetchone()

    if not emp:
        conn.close()
        flash("无此员工")
        return redirect('/employees')

    emp_dept = emp[0]

    if role == "dept_admin" and emp_dept != user_dept and user_dept != "人事部":
        conn.close()
        flash("只能管理本部门员工")
        return redirect('/employees')

    name = request.form.get('name')
    gender = request.form.get('gender')
    phone = request.form.get('phone')
    dept = request.form.get('dept')
    position = request.form.get('position')
    status = request.form.get('status')
    base_salary = request.form.get('base_salary', 0)

    c.execute('''UPDATE employees SET
        name=?, gender=?, phone=?, dept=?, position=?, status=?, base_salary=?
        WHERE id=?''',
              (name, gender, phone, dept, position, status, base_salary, id))

    conn.commit()
    conn.close()
    flash("修改成功")
    return redirect('/employees')

#删除员工信息
@app.route('/delete/<int:id>')
def delete(id):
    if not session.get("login"):
        return redirect('/')
    role = session.get("role")
    user_dept = session.get("dept")
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT dept FROM employees WHERE id=?", (id,))
    emp = c.fetchone()
    if not emp:
        conn.close()
        flash("无此员工")
        return redirect('/employees')
    emp_dept = emp[0]
    if role == "user":
        conn.close()
        flash("无权限")
        return redirect('/dashboard')
    if role == "dept_admin" and emp_dept != user_dept:
        conn.close()
        flash("只能管理本部门员工")
        return redirect('/employees')
    c.execute("DELETE FROM employees WHERE id=?", (id,))
    conn.commit()
    conn.close()
    flash("删除成功")
    return redirect('/employees')

#查看员工详情
@app.route('/detail/<int:id>')
def detail(id):
    if not session.get("login"):
        return redirect('/')
    role = session.get("role")
    user_dept = session.get("dept")
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT * FROM employees WHERE id=?", (id,))
    emp_info = c.fetchone()
    conn.close()
    return render_template('detail.html', emp=emp_info)


# 部门管理
@app.route('/departments')
def departments():
    if not session.get("login") or session.get("role") != "admin":
        flash("仅超级管理员可查看全部部门")
        return redirect('/dashboard')

    dept_list = ["党务部","人事部","教务部","评建办","财务部","后勤部","招生就业部","武装部"]
    return render_template('departments.html', departments=dept_list)

@app.route('/department/<dept_name>')
def department_detail(dept_name):
    if not session.get("login") or session.get("role") != "admin":
        flash("仅超级管理员可访问")
        return redirect('/dashboard')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT * FROM employees WHERE dept = ?", (dept_name,))
    employees = c.fetchall()
    conn.close()
    return render_template('department_detail.html', dept_name=dept_name, employees=employees)


# 用户管理
@app.route('/userlist')
def userlist():
    if not session.get("login") or session.get("role") != "admin":
        flash("仅超级管理员可访问")
        return redirect('/dashboard')
    keyword = request.args.get('keyword', '').strip()
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    if keyword:
        c.execute("SELECT id, username, name, role, dept FROM users WHERE username LIKE ? OR name LIKE ?",
                  (f'%{keyword}%', f'%{keyword}%'))
    else:
        c.execute("SELECT id, username, name, role, dept FROM users")
    users = c.fetchall()
    conn.close()
    return render_template('userlist.html', users=users)

#修改用户权限
@app.route('/set_role/<int:user_id>', methods=['POST'])
def set_role(user_id):
    if session.get("role") != "admin":
        flash("无权限")
        return redirect('/dashboard')
    current_user_id = session.get("user_id")
    if user_id == current_user_id:
        flash("不允许修改自己的账号！")
        return redirect('/userlist')
    role = request.form.get('role')
    dept = request.form.get('dept')
    if role == "admin":
        flash("无法设置超级管理员权限")
        return redirect('/userlist')
    if role not in ["user", "dept_admin"]:
        flash("无效角色")
        return redirect('/userlist')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT name FROM users WHERE id=?", (user_id,))
    user = c.fetchone()
    name = user[0] if user else ""
    c.execute("UPDATE users SET role=?, dept=? WHERE id=?", (role, dept, user_id))
    c.execute("SELECT * FROM employees WHERE name=? AND dept=?", (name, dept))
    if not c.fetchone():
        c.execute('''INSERT INTO employees (name, dept, phone, position, status)
                     VALUES (?, ?, '', '', '在职')''', (name, dept))
    conn.commit()
    conn.close()
    flash("角色设置成功")
    return redirect('/userlist')

# 删除用户
@app.route('/user/delete/<int:user_id>')
def user_delete(user_id):
    if session.get("role") != "admin":
        flash("仅超级管理员可删除用户")
        return redirect('/dashboard')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("DELETE FROM users WHERE id=?", (user_id,))
    conn.commit()
    conn.close()
    flash("用户已删除")
    return redirect('/userlist')


@app.route('/checkin')
def checkin():
    if not session.get("login"):
        return redirect('/')
    username = session.get("username")
    name = session.get("name")
    dept = session.get("dept")
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%Y-%m-%d %H:%M:%S")
    hour = now.hour
    minute = now.minute

    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT id FROM checkin WHERE username=? AND time LIKE ?",
              (username, f"{today}%"))
    records = c.fetchall()
    cnt = len(records)

    if cnt >= 2:
        flash("今日已打卡2次，无法再打")
        conn.close()
        return redirect("/dashboard")

    if cnt == 0:
        # 禁止8点前打卡
        if hour < 8:
            flash("8点前不能打卡，请8点后再试")
            conn.close()
            return redirect("/dashboard")
        # 迟到判断：8:30之后
        if hour > 9 or (hour == 9 and minute > 30):
            status = "迟到"
        else:
            status = "正常"
    else:
        # 第二次打卡（下班卡）
        if hour < 17:
            status = "早退"
        else:
            status = "正常"

    c.execute("INSERT INTO checkin (username,name,dept,time,status,comment) VALUES (?,?,?,?,?,?)",
              (username, name, dept, time_str, status, ""))
    conn.commit()
    conn.close()
    flash(f"打卡成功！状态：{status}")
    return redirect("/dashboard")
@app.route('/checkin/list')
def checkin_list():
    if not session.get("login"):
        return redirect('/')

    date = request.args.get("date", "")
    show_all = request.args.get("show_all", "")
    role = session.get("role")
    user_dept = session.get("dept")
    username = session.get("username")

    if not date and not show_all:
        date = datetime.now().strftime("%Y-%m-%d")

    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    if show_all:
        sql = '''
            SELECT 
                name,
                dept,
                DATE(time) as date,
                MIN(time) as checkin_time,
                MAX(time) as checkout_time,
                MAX(status) as status,
                MIN(id) as real_id
            FROM checkin
            WHERE 1=1
        '''
        params = []
        if role == "admin":
            pass
        elif role == "dept_admin":
            sql += " AND dept = ?"
            params.append(user_dept)
        else:
            sql += " AND username = ?"
            params.append(username)
        sql += " GROUP BY username, DATE(time) ORDER BY date DESC, checkin_time DESC"
        c.execute(sql, params)
        records = c.fetchall()
        conn.close()
        return render_template('checkin.html', records=records, date='')

    sql = '''
        SELECT 
            name,
            dept,
            DATE(time) as date,
            MIN(time) as checkin_time,
            MAX(time) as checkout_time,
            MAX(status) as status,
            MIN(id) as real_id
        FROM checkin
        WHERE 1=1
    '''
    params = []
    if date:
        sql += " AND DATE(time) = ?"
        params.append(date)
    if role == "admin":
        pass
    elif role == "dept_admin":
        sql += " AND dept = ?"
        params.append(user_dept)
    else:
        sql += " AND username = ?"
        params.append(username)

    sql += " GROUP BY username, DATE(time) ORDER BY date DESC, checkin_time DESC"
    c.execute(sql, params)
    records = c.fetchall()

    if date and role in ['admin', 'dept_admin']:
        if role == 'admin':
            c.execute("SELECT name, dept FROM employees WHERE status='在职'")
        else:
            c.execute("SELECT name, dept FROM employees WHERE dept=? AND status='在职'", (user_dept,))
        all_emps = c.fetchall()

        record_map = {(r[0], r[1]): r for r in records}

        new_records = list(records)
        now = datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        off_work_hour = 19   # 下班时间阈值（19点）

        for name, dept in all_emps:
            key = (name, dept)
            if key not in record_map:
                if date == today_str and now.hour < off_work_hour:
                    continue
                new_records.append((name, dept, date, '', '', '旷工', None))
        records = new_records
        records.sort(key=lambda x: x[0])

    elif date and role == 'user' and not records:
        name = session.get('name')
        dept = session.get('dept')
        records = [(name, dept, date, '', '', '旷工', None)]

    conn.close()
    return render_template('checkin.html', records=records, date=date)
@app.route('/checkin/add', methods=['POST'])
def checkin_add():
    role = session.get("role")
    if role not in ["admin", "dept_admin"]:
        flash("无权限")
        return redirect('/checkin/list')
    name = request.form['name']
    dept = request.form['dept']
    time = request.form['time']
    status = request.form.get('status', '正常')
    comment = request.form.get('comment', '')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT * FROM employees WHERE name=? AND dept=?", (name, dept))
    employee = c.fetchone()
    if not employee:
        flash("补卡失败：该员工不存在 或 部门不正确！")
        conn.close()
        return redirect('/checkin/list')
    c.execute("SELECT username FROM users WHERE name=? AND dept=?", (name, dept))
    user = c.fetchone()
    if not user:
        flash("补卡失败：该员工没有对应的系统账号！")
        conn.close()
        return redirect('/checkin/list')
    username = user[0]
    c.execute("INSERT INTO checkin (username, name, dept, time, status, comment) VALUES (?,?,?,?,?,?)",
              (username, name, dept, time, status, comment))
    conn.commit()
    conn.close()
    flash("补卡成功")
    return redirect('/checkin/list')
#修改考勤
@app.route('/checkin/edit/<int:id>', methods=['GET','POST'])
def checkin_edit(id):
    role = session.get("role")
    if role not in ["admin", "dept_admin"]:
        flash("无权限")
        return redirect('/checkin/list')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    if request.method == 'GET':
        c.execute("SELECT * FROM checkin WHERE id=?", (id,))
        record = c.fetchone()
        if not record:
            conn.close()
            flash("错误：该打卡记录不存在！")
            return redirect('/checkin/list')
        conn.close()
        return render_template('checkin_edit.html', record=record)
    time = request.form['time']
    status = request.form.get('status', '正常')
    comment = request.form.get('comment', '')
    c.execute("UPDATE checkin SET time=?, status=?, comment=? WHERE id=?", (time, status, comment, id))
    conn.commit()
    conn.close()
    flash("修改成功")
    return redirect('/checkin/list')

#删除考勤记录
@app.route('/checkin/delete/<int:id>')
def checkin_delete(id):
    role = session.get("role")
    if role not in ["admin", "dept_admin"]:
        flash("无权限")
        return redirect('/checkin/list')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("DELETE FROM checkin WHERE id=?", (id,))
    conn.commit()
    conn.close()
    flash("删除成功")
    return redirect('/checkin/list')

#导出考勤
@app.route("/export/attendance")
def export_attendance():
    if not session.get("login"):
        return redirect('/')
    wb = xlwt.Workbook()
    ws = wb.add_sheet("考勤记录")
    headers = ["姓名", "部门", "日期", "上班时间", "下班时间", "状态"]
    for col, title in enumerate(headers):
        ws.write(0, col, title)
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    sql = '''
        SELECT 
            name,
            dept,
            DATE(time) as date,
            MIN(time) as checkin_time,
            MAX(time) as checkout_time,
            MAX(status) as status
        FROM checkin
        GROUP BY username, DATE(time)
        ORDER BY date DESC
    '''
    c.execute(sql)
    rows = c.fetchall()
    conn.close()
    for row_idx, row in enumerate(rows, 1):
        for col_idx, val in enumerate(row):
            ws.write(row_idx, col_idx, val)
    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return send_file(
        buffer,
        mimetype="application/vnd.ms-excel",
        download_name="考勤记录.xls"
    )


from datetime import datetime

#绩效管理
@app.route('/performance')
def performance():
    if not session.get("login"):
        return redirect('/')

    # 获取月份参数，默认当前月份 YYYY-MM
    selected_month = request.args.get('month', datetime.now().strftime('%Y-%m'))

    # 普通用户分支
    if session.get("role") == 'user':
        conn = sqlite3.connect('data.db')
        c = conn.cursor()
        c.execute("""
            SELECT * FROM performance 
            WHERE name=? AND dept=? AND strftime('%Y-%m', time) = ? 
            ORDER BY time DESC
        """, (session.get('name'), session.get('dept'), selected_month))
        records = c.fetchall()
        conn.close()
        return render_template('performance.html', records=records, employees=[], selected_month=selected_month)

    # 以下只允许 admin 和 dept_admin
    if session.get("role") not in ["admin", "dept_admin"]:
        flash("您没有权限访问绩效考核模块！")
        return redirect('/dashboard')

    role = session.get("role")
    user_dept = session.get("dept")
    show_type = request.args.get("show", "")

    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    # 获取在职员工姓名列表
    if role == "admin":
        c.execute("SELECT name FROM employees WHERE status='在职'")
    else:
        c.execute("SELECT name FROM employees WHERE dept=? AND status='在职'", (user_dept,))
    active_names = [row[0] for row in c.fetchall()]
    placeholders = ','.join(['?'] * len(active_names))

    # 构建月份条件（用于所有绩效查询）
    month_condition = "AND strftime('%Y-%m', time) = ?"

    # 查询绩效记录（加入月份筛选）
    if role == "admin":
        if show_type == "single":
            c.execute(
                f"SELECT * FROM performance WHERE username='system' AND name IN ({placeholders}) {month_condition} ORDER BY time DESC LIMIT 1",
                active_names + [selected_month])
        elif show_type == "all":
            c.execute(
                f"SELECT * FROM performance WHERE username='system' AND name IN ({placeholders}) {month_condition} ORDER BY time DESC",
                active_names + [selected_month])
        else:
            c.execute(f"SELECT * FROM performance WHERE name IN ({placeholders}) {month_condition} ORDER BY time DESC",
                      active_names + [selected_month])
    else:  # dept_admin
        if show_type == "single":
            c.execute(
                f"SELECT * FROM performance WHERE dept=? AND username='system' AND name IN ({placeholders}) {month_condition} ORDER BY time DESC LIMIT 1",
                [user_dept] + active_names + [selected_month])
        elif show_type == "all":
            c.execute(
                f"SELECT * FROM performance WHERE dept=? AND username='system' AND name IN ({placeholders}) {month_condition} ORDER BY time DESC",
                [user_dept] + active_names + [selected_month])
        else:
            c.execute(f"SELECT * FROM performance WHERE dept=? AND name IN ({placeholders}) {month_condition} ORDER BY time DESC",
                      [user_dept] + active_names + [selected_month])

    records = c.fetchall()

    # 获取员工列表（用于前端下拉框）
    if role == "admin":
        c.execute("SELECT id, name, dept FROM employees WHERE status='在职'")
    else:
        c.execute("SELECT id, name, dept FROM employees WHERE dept=? AND status='在职'", (user_dept,))
    employees = c.fetchall()
    conn.close()

    return render_template('performance.html', records=records, employees=employees, selected_month=selected_month)

# 自动计算绩效（修正版）
@app.route('/auto_calc_performance')
def auto_calc_performance():
    if not session.get("login"):
        return redirect('/')
    if session.get("role") not in ["admin", "dept_admin"]:
        flash("无权限")
        return redirect('/dashboard')

    emp_id = request.args.get("emp_id", "")
    month = datetime.now().strftime("%Y-%m")

    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    if emp_id:
        c.execute("SELECT id, name, dept FROM employees WHERE id=?", (emp_id,))
    else:
        c.execute("SELECT id, name, dept FROM employees")
    employees = c.fetchall()

    for emp in employees:
        eid, name, dept = emp
        score = 100

        # 获取当月所有打卡记录（日期+状态）
        c.execute('''
            SELECT DATE(time), status
            FROM checkin
            WHERE name=? AND dept=? AND strftime('%Y-%m', time)=?
        ''', (name, dept, month))
        checkins = c.fetchall()  # 每条 (date, status)

        # 如果没有打卡记录，直接0分
        if not checkins:
            score = 0
        else:
            # 统计有打卡的日期集合
            dates_with_checkin = {row[0] for row in checkins}
            # 获取当月所有工作日
            import calendar
            year, mon = map(int, month.split('-'))
            _, last_day = calendar.monthrange(year, mon)
            for day in range(1, last_day + 1):
                date_str = f"{year}-{mon:02d}-{day:02d}"
                # 跳过周末
                weekday = datetime(year, mon, day).weekday()
                if weekday >= 5:
                    continue
                # 如果该日期没有打卡记录，扣20分（旷工）
                if date_str not in dates_with_checkin:
                    score -= 20

            # 逐条扣分：迟到、早退、事假、病假、旷工
            for date, status in checkins:
                if status == "迟到":
                    score -= 5
                elif status == "早退":
                    score -= 5
                elif status == "事假":
                    score -= 10
                elif status == "病假":
                    score -= 3
                elif status == "旷工":
                    score -= 20

        if score < 0:
            score = 0

        comment = f"系统自动计算 {month} | 考勤得分"
        create_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        c.execute('DELETE FROM performance WHERE name=? AND dept=? AND time LIKE ?', (name, dept, f"{month}%"))
        c.execute('INSERT INTO performance (username, name, dept, score, comment, time) VALUES (?,?,?,?,?,?)',
                  ("system", name, dept, score, comment, create_time))

    conn.commit()
    conn.close()

    if emp_id:
        flash("✅ 已完成该员工绩效自动计算")
        return redirect('/performance?show=all')
    else:
        flash("✅ 已完成全部员工绩效自动计算")
        return redirect('/performance?show=all')
#绩效录入
@app.route('/add_performance', methods=['POST'])
def add_performance():
    if not session.get("login"):
        return redirect('/')
    role = session.get("role")
    user_dept = session.get("dept")
    if role not in ["admin", "dept_admin"]:
        flash("无权限")
        return redirect('/dashboard')
    emp_id = request.form['emp_id']
    score = request.form['score']
    comment = request.form['comment']
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT name, dept FROM employees WHERE id=?", (emp_id,))
    emp = c.fetchone()
    if not emp:
        conn.close()
        flash("员工不存在")
        return redirect('/performance')
    name, dept = emp
    if role == "dept_admin" and dept != user_dept:
        conn.close()
        flash("只能给本部门员工录入绩效")
        return redirect('/performance')
    c.execute("INSERT INTO performance (username,name,dept,score,comment,time) VALUES (?,?,?,?,?,?)",
              (session['username'], name, dept, score, comment, now))
    conn.commit()
    conn.close()
    flash("绩效录入成功")
    return redirect('/performance')

#绩效修改
@app.route('/performance/edit/<int:id>', methods=['GET','POST'])
def performance_edit(id):
    role = session.get("role")
    if role not in ["admin", "dept_admin"]:
        flash("无权限")
        return redirect('/performance')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    if request.method == 'GET':
        c.execute("SELECT * FROM performance WHERE id=?", (id,))
        record = c.fetchone()
        conn.close()
        return render_template('performance_edit.html', record=record)
    score = request.form['score']
    comment = request.form['comment']
    c.execute("UPDATE performance SET score=?, comment=? WHERE id=?", (score, comment, id))
    conn.commit()
    conn.close()
    flash("绩效修改成功")
    return redirect('/performance')

#绩效删除
@app.route('/performance/delete/<int:id>')
def performance_delete(id):
    role = session.get("role")
    if role not in ["admin", "dept_admin"]:
        flash("无权限")
        return redirect('/performance')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("DELETE FROM performance WHERE id=?", (id,))
    conn.commit()
    conn.close()
    flash("绩效已删除")
    return redirect('/performance')


from datetime import datetime  # 确保文件顶部已导入

@app.route('/salary')
def salary():
    if not session.get("login"):
        return redirect("/login")

    username = session.get("username")
    name = session.get("name")
    role = session.get("role")
    dept = session.get("dept")

    # ---------- 新增：获取月份参数，默认当前月份 ----------
    selected_month = request.args.get('month', datetime.now().strftime('%Y-%m'))
    # -------------------------------------------------

    show_name = request.args.get("show_name", "")

    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    if role == "user":
        # 修改：加上 month 条件
        c.execute("SELECT * FROM salary WHERE name=? AND month=? ORDER BY month DESC", (name, selected_month))
    else:
        if show_name:
            if role == "admin":
                c.execute("SELECT * FROM salary WHERE name=? AND month=? ORDER BY month DESC", (show_name, selected_month))
            elif role == "dept_admin":
                c.execute("SELECT * FROM salary WHERE dept=? AND name=? AND month=? ORDER BY month DESC", (dept, show_name, selected_month))
        else:
            if role == "admin":
                c.execute("SELECT * FROM salary WHERE month=? ORDER BY month DESC", (selected_month,))
            elif role == "dept_admin":
                c.execute("SELECT * FROM salary WHERE dept=? AND month=? ORDER BY month DESC", (dept, selected_month))

    records = c.fetchall()
    conn.close()
    # 修改：把 selected_month 传给模板
    return render_template("salary.html", records=records, selected_month=selected_month)


@app.route('/auto_calc_salary')
def auto_calc_salary():
    if not session.get("login"):
        return redirect('/')
    role = session.get("role")
    if role not in ["admin", "dept_admin"]:
        flash("无权限操作薪资计算")
        return redirect('/salary')

    from flask import request
    name = request.args.get("name", "")
    now = datetime.now()
    month = now.strftime("%Y-%m")
    WORK_DAYS_PER_MONTH = 22
    OFF_WORK_HOUR = 19   # 下班时间阈值（19点）

    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    if name:
        c.execute("SELECT id, name, dept, base_salary FROM employees WHERE name=?", (name,))
    else:
        c.execute("SELECT id, name, dept, base_salary FROM employees")
    employees = c.fetchall()

    today = datetime.now().date()
    current_month_str = today.strftime("%Y-%m")

    for emp in employees:
        eid, emp_name, dept, base = emp
        base_salary = base if base else 0
        daily_wage = base_salary / WORK_DAYS_PER_MONTH

        # 查询当月所有打卡记录（状态+日期）
        c.execute('''
            SELECT status, DATE(time) as date
            FROM checkin
            WHERE name=? AND dept=? AND strftime('%Y-%m', time)=?
        ''', (emp_name, dept, month))
        all_records = c.fetchall()
        from collections import defaultdict
        date_statuses = defaultdict(list)
        for status, date in all_records:
            date_statuses[date].append(status)

        # 确定统计日期范围
        if month == current_month_str:
            start_day = 1
            end_day = today.day
        else:
            import calendar
            year, mon = map(int, month.split('-'))
            start_day = 1
            end_day = calendar.monthrange(year, mon)[1]

        total_salary = 0          # 出勤日薪累加
        deduction_extra = 0       # 迟到/早退/事假/病假扣款
        absent_days = 0           # 旷工天数

        year, mon = map(int, month.split('-'))
        for day in range(start_day, end_day + 1):
            date_str = f"{year}-{mon:02d}-{day:02d}"
            weekday = datetime(year, mon, day).weekday()
            if weekday >= 5:   # 跳过周末
                continue

            # 如果是今天且当前时间还未到下班时间，则跳过（不统计旷工也不统计出勤）
            if month == current_month_str and day == today.day and datetime.now().hour < OFF_WORK_HOUR:
                continue

            statuses = date_statuses.get(date_str, [])
            if not statuses:
                # 无任何打卡记录 -> 旷工
                absent_days += 1
                continue

            # 有打卡记录，判断是否算出勤（事假、病假不算出勤）
            is_work = any(s not in ['事假', '病假'] for s in statuses)
            if is_work:
                total_salary += daily_wage

            # 额外扣款（基于每条记录）
            for s in statuses:
                if s == "迟到" or s == "早退":
                    deduction_extra += 20
                elif s == "事假":
                    deduction_extra += 50
                elif s == "病假":
                    deduction_extra += 20

        # 旷工扣款 = 旷工天数 × 日薪
        absent_deduction = absent_days * daily_wage

        # 查询绩效分数并计算奖金
        c.execute('''
            SELECT score FROM performance
            WHERE name=? AND dept=? AND time LIKE ?
        ''', (emp_name, dept, f"{month}%"))
        perf = c.fetchone()
        try:
            score = int(perf[0]) if perf else 70
        except:
            score = 70
        bonus = (score - 60) * 5
        if bonus < 0:
            bonus = 0

        # 实发工资 = 出勤日薪累加 - 额外扣款 + 奖金
        final = total_salary - deduction_extra + bonus
        if final < 0:
            final = 0

        # 考勤扣款（展示用）= 旷工扣款 + 额外扣款
        deduction = absent_deduction + deduction_extra

        final = round(final, 2)
        deduction = round(deduction, 2)

        # 删除旧记录并插入新记录
        c.execute('DELETE FROM salary WHERE name=? AND dept=? AND month=?', (emp_name, dept, month))
        c.execute(
            'INSERT INTO salary (name, dept, month, base_salary, deduction, bonus, final_salary) VALUES (?,?,?,?,?,?,?)',
            (emp_name, dept, month, base_salary, deduction, bonus, final))

    conn.commit()
    conn.close()
    flash("计算完成")

    current_month = datetime.now().strftime('%Y-%m')
    if name:
        return redirect(f"/salary?show_name={name}&month={current_month}")
    else:
        return redirect(f"/salary?month={current_month}")


@app.route('/salary/del/<int:id>')
def salary_del(id):
    if not session.get("login"):
        return redirect('/')
    if session.get("role") != "admin":
        flash("无权限")
        return redirect('/dashboard')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("DELETE FROM salary WHERE id=?", (id,))
    conn.commit()
    conn.close()
    return redirect('/salary')


# 招聘管理
@app.route('/recruitment')
def recruitment():
    if not session.get("login"):
        return redirect('/')
    role = session.get("role")
    dept = session.get("dept")
    if role != "admin" and dept != "人事部":
        flash("仅人事部或超级管理员可访问招聘模块")
        return redirect('/dashboard')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT * FROM recruitment ORDER BY create_time DESC")
    records = c.fetchall()
    conn.close()
    return render_template('recruitment.html', records=records)

# 添加招聘岗位
@app.route('/recruitment/add', methods=['POST'])
def recruitment_add():
    if not session.get("login"):
        return redirect('/')
    role = session.get("role")
    dept = session.get("dept")
    if role != "admin" and dept != "人事部":
        flash("无权限")
        return redirect('/recruitment')
    job = request.form['job']
    dept = request.form['dept']
    num = int(request.form['num'])
    requirement = request.form['requirement']
    create_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute('''INSERT INTO recruitment (job, dept, num, requirement, status, create_time)
                 VALUES (?,?,?,?,?,?)''',
              (job, dept, num, requirement, '招聘中', create_time))
    conn.commit()
    conn.close()
    flash("招聘岗位添加成功")
    return redirect('/recruitment')

# 修改招聘状态
@app.route('/recruitment/status/<int:id>', methods=['POST'])
def recruitment_status(id):
    if not session.get("login"):
        return redirect('/')
    role = session.get("role")
    dept = session.get("dept")
    if role != "admin" and dept != "人事部":
        flash("无权限")
        return redirect('/recruitment')
    status = request.form['status']
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("UPDATE recruitment SET status=? WHERE id=?", (status, id))
    conn.commit()
    conn.close()
    flash("状态更新成功")
    return redirect('/recruitment')

# 删除招聘岗位
@app.route('/recruitment/delete/<int:id>')
def recruitment_delete(id):
    if not session.get("login"):
        return redirect('/')
    role = session.get("role")
    dept = session.get("dept")
    if role != "admin" and dept != "人事部":
        flash("无权限")
        return redirect('/recruitment')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("DELETE FROM recruitment WHERE id=?", (id,))
    conn.commit()
    conn.close()
    flash("招聘岗位已删除")
    return redirect('/recruitment')



if __name__ == '__main__':
    init_db()
    def open_browser():
        webbrowser.open('http://127.0.0.1:5000')
    threading.Thread(target=open_browser).start()
    app.run(debug=True, use_reloader=False)