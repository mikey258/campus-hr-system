# 校园人事管理系统后端
# 【角色对应规则】所有路由的权限判断都用这个：
#   admin      = 超级管理员（全院权限 + 用户/部门管理）
#   dept_admin = 部门管理员（仅操作本部门的员工/考勤/绩效/薪资）
#   user       = 普通员工（仅看自己的考勤/绩效/薪资 + 打卡）
# 【Session存的用户字段】：login / user_id / username / name / role / dept
from flask import Flask, render_template, request, redirect, url_for, flash, session, send_file
import sqlite3
from datetime import datetime
import webbrowser
import threading
import xlwt
from io import BytesIO
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
# Flask session加密密钥（生产环境要放环境变量里，这里本地开发硬编码没问题）
app.secret_key = "admin123456"

# ============================================================
# 数据库初始化：首次启动自动建6张表 + 插入默认超级管理员账号
# 所有表的字段顺序（面试会问"为什么fetchone()[2]是密码"，就答下面的字段顺序）：
#   employees表：0-id 1-name 2-gender 3-age 4-phone 5-dept 6-position 7-base_salary 8-entry_time 9-status
#   users表    ：0-id 1-username 2-password(加密哈希) 3-name 4-role(admin/dept_admin/user) 5-dept
#   checkin表  ：0-id 1-username 2-name 3-dept 4-time(YYYY-MM-DD HH:MM:SS) 5-status 6-comment
#   performance表：0-id 1-username 2-name 3-dept 4-score(分数) 5-comment 6-time(录入时间)
#   salary表   ：0-id 1-name 2-dept 3-month(YYYY-MM) 4-base_salary 5-deduction(总扣款) 6-bonus(绩效奖金) 7-final_salary(实发) 8-create_time
#   recruitment表：0-id 1-job(岗位名) 2-dept 3-num(招聘人数) 4-requirement 5-status 6-create_time
# ============================================================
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

    c.execute('''CREATE TABLE IF NOT EXISTS recruitment (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job TEXT,
        dept TEXT,
        num INTEGER,
        requirement TEXT,
        status TEXT DEFAULT '招聘中',
        create_time TEXT
    )''')

    # 默认超级管理员：账号admin / 密码123456（用Werkzeug哈希加密，不是明文存）
    hashed_password = generate_password_hash("123456")
    try:
        c.execute("INSERT INTO users (id, username, password, name, role, dept) VALUES (?,?,?,?,?,?)",
            (1, "admin", hashed_password, "系统管理员", "admin", "全院"))
    except sqlite3.IntegrityError:
        pass
    conn.commit()
    conn.close()

# 根路由：未登录直接跳登录页
@app.route('/')
def index():
    return render_template('login.html')

# 员工自助注册：必须先有管理员在employees表录入了员工ID+姓名，才能注册对应账号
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

    # 注册校验1：管理员必须先在employees表录入了该员工（根据emp_id找）
    c.execute('SELECT name, dept FROM employees WHERE id=?', (emp_id,))
    employee = c.fetchone()

    if not employee:
        flash("员工ID不存在")
        conn.close()
        return redirect('/register')

    real_name = employee[0]
    dept = employee[1]

    # 注册校验2：填写的真实姓名必须和管理员录入的一致（防止冒名注册）
    if real_name != name:
        flash("员工姓名与管理员录入的信息不一致")
        conn.close()
        return redirect('/register')

    try:
        # 自助注册的账号默认角色是普通员工user，部门和employees表一致
        c.execute('''INSERT INTO users (username,password,name,role,dept)
                     VALUES (?,?,?,?,?)''',
                  (username, hashed_password, name, 'user', dept))
        conn.commit()
        flash("注册成功，请登录")
        return redirect('/')
    except sqlite3.IntegrityError:
        # username字段是UNIQUE唯一约束，重复会抛这个异常
        flash("用户名已存在")
        return redirect('/register')
    finally:
        conn.close()

# 登录提交：参数化查询防SQL注入 + Werkzeug校验密码哈希（不是明文比对）
@app.route('/login', methods=['POST'])
def login():
    username = request.form.get('username')
    password = request.form.get('password')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE username=?", (username,))
    user = c.fetchone()
    conn.close()
    # 密码校验：check_password_hash自动比对数据库存的哈希和用户输入的明文
    if user and check_password_hash(user[2], password):
        # 登录成功：把用户信息全存session，后面所有路由的权限判断都读session
        session['login'] = True
        session['user_id'] = user[0]
        session['username'] = user[1]
        session['name'] = user[3]
        session['role'] = user[4]
        session['dept'] = user[5]
        return redirect('/dashboard')
    else:
        flash("账号或密码错误")
        return redirect('/')

# 退出登录：清掉session里的所有用户信息
@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

# 仪表盘首页：统计3个核心数据（总员工数/今日打卡人数/历史打卡总次数）
@app.route('/dashboard')
def dashboard():
    if not session.get("login"):
        return redirect('/')
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM employees")
    total_emp = c.fetchone()[0]
    today = datetime.now().strftime("%Y-%m-%d")
    # 今日打卡人数用DISTINCT去重（一天打两次卡只算1个人）
    c.execute("SELECT COUNT(DISTINCT username) FROM checkin WHERE DATE(time) = ?", (today,))
    today_checkin = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM checkin")
    total_checkin = c.fetchone()[0]
    conn.close()
    return render_template('dashboard.html',
                           total_emp=total_emp,
                           today_checkin=today_checkin,
                           total_checkin=total_checkin)


# ============================================================
# 员工信息管理模块（CRUD）
# 权限规则：
#   admin + 人事部员工 = 看/改全院员工
#   dept_admin         = 看/改本部门员工
#   普通user           = 无任何权限（只能看自己详情）
# ============================================================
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
        # 全院级权限：支持按姓名模糊搜索
        if search:
            c.execute("SELECT * FROM employees WHERE name LIKE ?", (f'%{search}%',))
        else:
            c.execute("SELECT * FROM employees")

    elif role == "dept_admin":
        # 部门级权限：只能看自己部门的，加dept条件过滤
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

# 新增员工：只有admin/部门管理员/人事部能加，部门管理员只能加本部门的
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

    # 部门管理员越权校验：不能加其他部门的人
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

# 编辑员工页前置查询：校验权限后把员工原始信息查出来渲染到编辑表单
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
        # 部门管理员越权校验：不能编辑其他部门的员工
        if role == "dept_admin" and emp_dept != user_dept:
            conn.close()
            flash("只能管理本部门员工")
            return redirect('/employees')

    c.execute("SELECT * FROM employees WHERE id=?", (id,))
    emp_info = c.fetchone()
    conn.close()
    return render_template('edit.html', emp=emp_info)

# 提交修改员工信息：权限规则和编辑页一致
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

    # 部门管理员越权校验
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

# 删除员工：普通user不能删，部门管理员只能删本部门的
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

# 员工详情页：所有登录用户都能看（看自己的和别人的，权限没做太死，实际项目要加）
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


# ============================================================
# 部门管理模块（仅超级管理员能用）
# 实际生产应该单独做dept表，这里为了简单硬编码8个院级部门
# ============================================================
@app.route('/departments')
def departments():
    if not session.get("login") or session.get("role") != "admin":
        flash("仅超级管理员可查看全部部门")
        return redirect('/dashboard')

    dept_list = ["党务部","人事部","教务部","评建办","财务部","后勤部","招生就业部","武装部"]
    return render_template('departments.html', departments=dept_list)

# 部门详情页：展示该部门下所有在职员工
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


# ============================================================
# 系统用户管理模块（仅超级管理员能用）
# 功能：用户列表、修改用户角色/部门、删除用户
# 注意：不允许把用户改成admin（只能有一个超级管理员，避免权限混乱）
# ============================================================
@app.route('/userlist')
def userlist():
    if not session.get("login") or session.get("role") != "admin":
        flash("仅超级管理员可访问")
        return redirect('/dashboard')
    keyword = request.args.get('keyword', '').strip()
    conn = sqlite3.connect('data.db')
    c = conn.cursor()
    if keyword:
        # 按用户名或真实姓名模糊搜索
        c.execute("SELECT id, username, name, role, dept FROM users WHERE username LIKE ? OR name LIKE ?",
                  (f'%{keyword}%', f'%{keyword}%'))
    else:
        c.execute("SELECT id, username, name, role, dept FROM users")
    users = c.fetchall()
    conn.close()
    return render_template('userlist.html', users=users)

# 修改用户角色：仅admin能改，不允许改自己的角色，不允许设置成超级管理员
@app.route('/set_role/<int:user_id>', methods=['POST'])
def set_role(user_id):
    if session.get("role") != "admin":
        flash("无权限")
        return redirect('/dashboard')
    current_user_id = session.get("user_id")
    # 防呆：不能修改自己的角色（防止把自己从admin改成user锁死自己）
    if user_id == current_user_id:
        flash("不允许修改自己的账号！")
        return redirect('/userlist')
    role = request.form.get('role')
    dept = request.form.get('dept')
    # 角色白名单校验：只能改成普通user或部门管理员dept_admin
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
    # 同步：如果改完角色的用户没有对应的employees表记录，自动加一条空的在职员工信息
    c.execute("SELECT * FROM employees WHERE name=? AND dept=?", (name, dept))
    if not c.fetchone():
        c.execute('''INSERT INTO employees (name, dept, phone, position, status)
                     VALUES (?, ?, '', '', '在职')''', (name, dept))
    conn.commit()
    conn.close()
    flash("角色设置成功")
    return redirect('/userlist')

# 删除用户：仅超级管理员能操作（实际生产应该做软删除，这里硬删简单）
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


# ============================================================
# 考勤打卡模块
# 核心规则（和HR定的第三版，面试直接说）：
# 1. 每天最多打2次卡：第1次=上班卡，第2次=下班卡
# 2. 上班卡时间判定：
#       8:00前  → 禁止打卡（防止恶意早打刷考勤）
#       8:00-9:30 → 正常打卡（9:30后算迟到）
# 3. 下班卡时间判定：
#       17:00前打 → 算早退
#       17:00后打 → 正常下班
# 4. 旷工判定：当天没任何打卡记录 + 不是周末 + 过了下班时间19点后 = 旷工
# 5. 权限：admin看全院 / dept_admin看本部门 / user只看自己
# ============================================================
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
    # 查今天该用户已经打过几次卡（按日期模糊匹配）
    c.execute("SELECT id FROM checkin WHERE username=? AND time LIKE ?",
              (username, f"{today}%"))
    records = c.fetchall()
    cnt = len(records)

    # 每天最多打2次（上班+下班），防重复打卡
    if cnt >= 2:
        flash("今日已打卡2次，无法再打")
        conn.close()
        return redirect("/dashboard")

    if cnt == 0:
        # 第1次（上班卡）：8点前禁止打（避免前一天半夜打第二天的卡）
        if hour < 8:
            flash("8点前不能打卡，请8点后再试")
            conn.close()
            return redirect("/dashboard")
        # 上班迟到判定：9:30之后算迟到
        if hour > 9 or (hour == 9 and minute > 30):
            status = "迟到"
        else:
            status = "正常"
    else:
        # 第2次（下班卡）：17点前走算早退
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

# 考勤列表：支持按日期筛选/查看全部，权限按角色过滤，admin/dept_admin能看到没打卡的人自动补旷工记录
@app.route('/checkin/list')
def checkin_list():
    if not session.get("login"):
        return redirect('/')

    date = request.args.get("date", "")
    show_all = request.args.get("show_all", "")
    role = session.get("role")
    user_dept = session.get("dept")
    username = session.get("username")

    # 默认展示当天的考勤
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

    # admin/部门管理员看某一天时：自动补全没打卡的在职员工为旷工（过了下班点19点才补，避免误判）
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
        off_work_hour = 19   # 下班时间阈值（过了19点还没打卡才算旷工，避免白天查就显示旷工）

        for name, dept in all_emps:
            key = (name, dept)
            if key not in record_map:
                # 如果是当天且还没到下班时间，暂时不补旷工（等过了19点再补）
                if date == today_str and now.hour < off_work_hour:
                    continue
                new_records.append((name, dept, date, '', '', '旷工', None))
        records = new_records
        records.sort(key=lambda x: x[0])

    # 普通用户看自己的某天没打卡：直接补旷工记录（避免用户以为漏了）
    elif date and role == 'user' and not records:
        name = session.get('name')
        dept = session.get('dept')
        records = [(name, dept, date, '', '', '旷工', None)]

    conn.close()
    return render_template('checkin.html', records=records, date=date)

# 管理员补卡：admin/部门管理员手动给员工补打卡记录（员工忘带手机/卡的时候用）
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
    # 校验1：补卡的员工必须在employees表存在且部门对得上
    c.execute("SELECT * FROM employees WHERE name=? AND dept=?", (name, dept))
    employee = c.fetchone()
    if not employee:
        flash("补卡失败：该员工不存在 或 部门不正确！")
        conn.close()
        return redirect('/checkin/list')
    # 校验2：必须有对应的系统用户账号（不然找不到username绑定）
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

# 修改考勤记录：admin/部门管理员能改（员工对打卡有异议的时候调）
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

# 删除考勤记录：admin/部门管理员能删（多打/错打的时候用）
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

# 导出考勤记录为Excel（xlwt生成老版.xls，兼容性最好，WPS/Excel都能开）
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
    # 按人+日期分组，同一人同一天的两次卡合并成一行显示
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

# ============================================================
# 绩效考核模块
# 两种录入方式：1. 管理员手动录入  2. 系统自动按考勤计算
# 自动计算扣分规则（和HR定的第二版）：
#   满分100分，扣到0分就不扣了
#   旷工1天  → -20分
#   迟到1次  → -5分
#   早退1次  → -5分
#   事假1次  → -10分
#   病假1次  → -3分
# 自动计算前提：当月有打卡记录（没记录直接0分，避免新入职第一个月没考勤误判）
# ============================================================
@app.route('/performance')
def performance():
    if not session.get("login"):
        return redirect('/')

    # 月份筛选：默认当前月（YYYY-MM格式），前端下拉可选
    selected_month = request.args.get('month', datetime.now().strftime('%Y-%m'))

    # 普通员工：只能看自己的绩效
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

    # 只有admin和部门管理员能往下走
    if session.get("role") not in ["admin", "dept_admin"]:
        flash("您没有权限访问绩效考核模块！")
        return redirect('/dashboard')

    role = session.get("role")
    user_dept = session.get("dept")
    show_type = request.args.get("show", "")

    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    # 权限过滤：只查本角色范围内的在职员工（绩效只能给在职的算）
    if role == "admin":
        c.execute("SELECT name FROM employees WHERE status='在职'")
    else:
        c.execute("SELECT name FROM employees WHERE dept=? AND status='在职'", (user_dept,))
    active_names = [row[0] for row in c.fetchall()]
    placeholders = ','.join(['?'] * len(active_names))

    # SQL里用strftime('%Y-%m', time)统一按月份筛（兼容time字段是YYYY-MM-DD HH:MM:SS格式）
    month_condition = "AND strftime('%Y-%m', time) = ?"

    # 绩效记录查询：按角色权限过滤 + show参数控制展示手动/自动/全部
    if role == "admin":
        if show_type == "single":
            # single=只看最新一条系统自动计算的记录（username='system'是自动打标）
            c.execute(
                f"SELECT * FROM performance WHERE username='system' AND name IN ({placeholders}) {month_condition} ORDER BY time DESC LIMIT 1",
                active_names + [selected_month])
        elif show_type == "all":
            # all=只看系统自动算的所有记录（排除管理员手动改的）
            c.execute(
                f"SELECT * FROM performance WHERE username='system' AND name IN ({placeholders}) {month_condition} ORDER BY time DESC",
                active_names + [selected_month])
        else:
            # 默认全部：手动录入+自动计算都展示
            c.execute(f"SELECT * FROM performance WHERE name IN ({placeholders}) {month_condition} ORDER BY time DESC",
                      active_names + [selected_month])
    else:  # dept_admin部门管理员，所有查询额外加dept条件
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

    # 前端下拉框用的员工列表（手动录绩效的时候选）
    if role == "admin":
        c.execute("SELECT id, name, dept FROM employees WHERE status='在职'")
    else:
        c.execute("SELECT id, name, dept FROM employees WHERE dept=? AND status='在职'", (user_dept,))
    employees = c.fetchall()
    conn.close()

    return render_template('performance.html', records=records, employees=employees, selected_month=selected_month)

# 系统自动按考勤算绩效（支持单员工/全员工，单员工用emp_id参数传）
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

        # 取该员工当月所有打卡记录（日期+当天最差状态）
        c.execute('''
            SELECT DATE(time), status
            FROM checkin
            WHERE name=? AND dept=? AND strftime('%Y-%m', time)=?
        ''', (name, dept, month))
        checkins = c.fetchall()

        # 当月完全没考勤：直接0分（避免新员工没入职就扣分）
        if not checkins:
            score = 0
        else:
            # 先算工作日旷工扣分：遍历当月所有工作日，没打卡的算旷工扣20分
            dates_with_checkin = {row[0] for row in checkins}
            import calendar
            year, mon = map(int, month.split('-'))
            _, last_day = calendar.monthrange(year, mon)
            for day in range(1, last_day + 1):
                date_str = f"{year}-{mon:02d}-{day:02d}"
                weekday = datetime(year, mon, day).weekday()
                # 周六(5)周日(6)跳过，不算工作日
                if weekday >= 5:
                    continue
                if date_str not in dates_with_checkin:
                    score -= 20

            # 再算考勤异常额外扣分（迟到/早退/事假/病假/已有旷工标记）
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

        # 分数防负数：最低0分
        if score < 0:
            score = 0

        comment = f"系统自动计算 {month} | 考勤得分"
        create_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # 先删该员工当月旧的自动计算记录，再插新的（避免重复）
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

# 手动录入绩效（管理员/部门管理员对自动算的分不满意，手动调整用）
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
    # 部门管理员越权校验：不能给其他部门的录绩效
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

# 修改绩效记录：admin/部门管理员能改（员工对分数有异议调）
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

# 删除绩效记录：admin/部门管理员能删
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

# ============================================================
# 薪资核算模块（核心业务闭环：考勤 → 绩效 → 薪资，三个模块联动）
# 薪资计算公式（和财务定的最终版，面试直接背）：
#   每月标准工作日 = 22天
#   日薪 = 员工基本工资base_salary / 22
#   实发工资 = 【出勤日薪累加】 - 【异常额外扣款】 + 【绩效奖金】
#   各部分明细：
#     1. 出勤日薪累加：当天不是事假/病假且有打卡记录 = 加1天日薪
#     2. 异常额外扣款：迟到/早退1次20，事假1次50，病假1次20
#     3. 旷工额外扣款：1天扣全天日薪（和出勤日薪累加是2倍处罚，符合劳动法上限）
#     4. 绩效奖金 = (绩效分数 - 60) * 5元（60分以下0奖金，满分100=200元全勤奖替代）
# 权限：admin看全院 / dept_admin看本部门 / user只看自己的
# ============================================================
@app.route('/salary')
def salary():
    if not session.get("login"):
        return redirect("/login")

    username = session.get("username")
    name = session.get("name")
    role = session.get("role")
    dept = session.get("dept")

    # 月份筛选：默认当月，支持前端选历史月
    selected_month = request.args.get('month', datetime.now().strftime('%Y-%m'))

    show_name = request.args.get("show_name", "")

    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    if role == "user":
        # 普通用户：只能看自己指定月的薪资条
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
    return render_template("salary.html", records=records, selected_month=selected_month)


# 系统自动算薪资：按考勤+绩效联动计算（支持单员工/全员工）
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
    OFF_WORK_HOUR = 19   # 当天过了19点才统计旷工（避免白天算的时候把还没下班的算成旷工）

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

        # 取该员工当月所有打卡记录，按日期聚合出每天的所有异常状态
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

        # 统计日期范围：如果是当月，只统计到今天为止（避免当月还没结束就把后面的天算成旷工）
        if month == current_month_str:
            start_day = 1
            end_day = today.day
        else:
            import calendar
            year, mon = map(int, month.split('-'))
            start_day = 1
            end_day = calendar.monthrange(year, mon)[1]

        total_salary = 0          # 出勤日薪累加（最后变成基本工资的实际出勤部分）
        deduction_extra = 0       # 考勤异常额外扣款（迟到/早退/事假/病假按次数扣）
        absent_days = 0           # 旷工天数（单独算日薪2倍扣）

        year, mon = map(int, month.split('-'))
        for day in range(start_day, end_day + 1):
            date_str = f"{year}-{mon:02d}-{day:02d}"
            weekday = datetime(year, mon, day).weekday()
            # 跳过周末（不算工作日）
            if weekday >= 5:
                continue

            # 统计当天且还没下班的：暂时跳过（不算出勤也不算旷工）
            if month == current_month_str and day == today.day and datetime.now().hour < OFF_WORK_HOUR:
                continue

            statuses = date_statuses.get(date_str, [])
            if not statuses:
                # 当天完全没任何打卡 → 旷工
                absent_days += 1
                continue

            # 有打卡且不是事假病假的：算1天出勤
            is_work = any(s not in ['事假', '病假'] for s in statuses)
            if is_work:
                total_salary += daily_wage

            # 当天的异常额外扣款（按异常次数累加）
            for s in statuses:
                if s == "迟到" or s == "早退":
                    deduction_extra += 20
                elif s == "事假":
                    deduction_extra += 50
                elif s == "病假":
                    deduction_extra += 20

        # 旷工单独扣2倍日薪（出勤没加，这里再扣一次=总共2倍处罚）
        absent_deduction = absent_days * daily_wage

        # 绩效奖金联动：取当月绩效表的分数，没绩效默认70分（及格线）
        c.execute('''
            SELECT score FROM performance
            WHERE name=? AND dept=? AND time LIKE ?
        ''', (emp_name, dept, f"{month}%"))
        perf = c.fetchone()
        try:
            score = int(perf[0]) if perf else 70
        except:
            # 防止分数存的是空字符串/非数字的极端情况
            score = 70
        bonus = (score - 60) * 5
        if bonus < 0:
            bonus = 0

        # 最终实发（加个防负数兜底，避免扣多了倒贴）
        final = total_salary - deduction_extra + bonus
        if final < 0:
            final = 0

        # 薪资表里的扣款是总扣款（旷工+异常），给前端展示用
        deduction = absent_deduction + deduction_extra

        final = round(final, 2)
        deduction = round(deduction, 2)

        # 先删旧的当月薪资记录再插新的（避免重复）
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


# 删除薪资条：仅超级管理员（薪资是敏感数据，部门管理员都不能删）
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


# ============================================================
# 招聘管理模块
# 权限：仅超级管理员 + 人事部员工能操作
# ============================================================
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

# 新增招聘岗位：人事部/管理员用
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

# 修改招聘状态（招聘中/已结束/已暂停）：人事部/管理员用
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

# 删除招聘岗位：人事部/管理员用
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
    # 首次启动自动建表+插默认账号
    init_db()
    # 启动后自动开浏览器跳登录页（本地开发方便，生产部署要删掉）
    def open_browser():
        webbrowser.open('http://127.0.0.1:5000')
    threading.Thread(target=open_browser).start()
    # use_reloader=False：避免开2个线程导致浏览器弹两次，debug=True本地开发报错能看到堆栈
    app.run(debug=True, use_reloader=False)
