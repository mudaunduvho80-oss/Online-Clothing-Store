import os, sqlite3, secrets
from functools import wraps
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-before-deployment")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
DB = os.path.join(app.root_path, "romex.db")
UPLOAD = os.path.join(app.root_path, "static", "uploads")
os.makedirs(UPLOAD, exist_ok=True)

def db():
    con=sqlite3.connect(DB); con.row_factory=sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, phone TEXT, password TEXT NOT NULL, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT DEFAULT '', category TEXT NOT NULL, price REAL NOT NULL, stock INTEGER NOT NULL DEFAULT 0, image TEXT DEFAULT 'Shop1.jpeg', active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), full_name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL, address TEXT NOT NULL, city TEXT NOT NULL, province TEXT NOT NULL, notes TEXT, total REAL NOT NULL, status TEXT NOT NULL DEFAULT 'Pending', created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS order_items(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE, product_id INTEGER, product_name TEXT NOT NULL, price REAL NOT NULL, quantity INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY, visitor TEXT NOT NULL, visited TEXT NOT NULL);
        """)
        if c.execute("SELECT COUNT(*) FROM products").fetchone()[0]==0:
            rows=[
            ("RØMEX Essential Tee","Everyday premium streetwear tee.","T-Shirts",299,25,"Shop1.jpeg"),
            ("Core Pullover Hoodie","Comfortable everyday pullover hoodie.","Hoodies",499,12,"Shop2.jpeg"),
            ("Street Utility Jacket","A statement layer for everyday wear.","Jackets",799,8,"Shop3.jpeg"),
            ("Everyday Track Pants","Relaxed fit track pants.","Tracksuits",449,15,"Shop4.jpeg"),
            ("Oversized Graphic Tee","Oversized graphic streetwear tee.","T-Shirts",329,20,"Shop5.jpeg"),
            ("RØMEX New Drop","A fresh addition to the collection.","More",399,10,"New1.jpeg")]
            c.executemany("INSERT INTO products(name,description,category,price,stock,image,created) VALUES(?,?,?,?,?,?,?)",[(a,b,d,e,f,g,datetime.now().isoformat()) for a,b,d,e,f,g in rows])
        email=os.environ.get("ADMIN_EMAIL","mudaunduvho@admin").lower()
        pw=os.environ.get("ADMIN_PASSWORD","12345678")
        if not c.execute("SELECT id FROM users WHERE email=?",(email,)).fetchone():
            c.execute("INSERT INTO users(name,email,phone,password,created) VALUES(?,?,?,?,?)",("RØMEX Administrator",email,"",generate_password_hash(pw),datetime.now().isoformat()))

def admin_required(fn):
    @wraps(fn)
    def wrapped(*a,**kw):
        if not session.get("admin"): return redirect(url_for("admin_login"))
        return fn(*a,**kw)
    return wrapped

@app.context_processor
def globals_for_templates():
    count=sum(int(v) for v in session.get("cart",{}).values())
    return {"cart_count":count,"current_user":session.get("user"),"money":lambda n: f"R{float(n):,.2f}"}

@app.before_request
def count_visit():
    if request.endpoint and not request.endpoint.startswith("static") and not request.path.startswith("/admin"):
        token=session.get("visitor")
        if not token:
            token=secrets.token_hex(16); session["visitor"]=token
            with db() as c: c.execute("INSERT INTO visits(visitor,visited) VALUES(?,?)",(token,datetime.now().date().isoformat()))

@app.route("/")
def home():
    with db() as c: products=c.execute("SELECT * FROM products WHERE active=1 ORDER BY id DESC LIMIT 4").fetchall()
    return render_template("home.html",products=products)

@app.route("/shop")
def shop():
    category=request.args.get("category","")
    sort=request.args.get("sort","newest")
    sql="SELECT * FROM products WHERE active=1"; args=[]
    if category: sql+=" AND category=?"; args.append(category)
    sql += {"price_asc":" ORDER BY price ASC","price_desc":" ORDER BY price DESC"}.get(sort," ORDER BY id DESC")
    with db() as c:
        products=c.execute(sql,args).fetchall()
        categories=[r[0] for r in c.execute("SELECT DISTINCT category FROM products WHERE active=1 ORDER BY category")]
    return render_template("shop.html",products=products,categories=categories,category=category,sort=sort)

@app.route("/product/<int:product_id>")
def product(product_id):
    with db() as c: item=c.execute("SELECT * FROM products WHERE id=? AND active=1",(product_id,)).fetchone()
    if not item: abort(404)
    return render_template("product.html",product=item)

@app.post("/cart/add/<int:product_id>")
def add_cart(product_id):
    with db() as c: p=c.execute("SELECT * FROM products WHERE id=? AND active=1",(product_id,)).fetchone()
    if not p: abort(404)
    qty=max(1,min(int(request.form.get("quantity",1)),99))
    cart=session.get("cart",{}); key=str(product_id)
    cart[key]=min(int(cart.get(key,0))+qty,int(p["stock"]))
    session["cart"]=cart; flash("Added to your cart.")
    return redirect(request.referrer or url_for("shop"))

@app.route("/cart")
def cart():
    items=[]; total=0; cart_data=session.get("cart",{})
    with db() as c:
        for pid,qty in cart_data.items():
            p=c.execute("SELECT * FROM products WHERE id=? AND active=1",(int(pid),)).fetchone()
            if p:
                q=min(int(qty),p["stock"]); subtotal=q*p["price"]; total+=subtotal
                items.append({"product":p,"quantity":q,"subtotal":subtotal})
    return render_template("cart.html",items=items,total=total)

@app.post("/cart/update")
def update_cart():
    cart={}
    with db() as c:
        for pid,raw in request.form.items():
            if not pid.isdigit(): continue
            p=c.execute("SELECT stock FROM products WHERE id=? AND active=1",(int(pid),)).fetchone()
            if p:
                try: q=max(0,min(int(raw),p["stock"]))
                except ValueError: q=0
                if q: cart[pid]=q
    session["cart"]=cart; flash("Cart updated.")
    return redirect(url_for("cart"))

@app.post("/cart/remove/<int:product_id>")
def remove_cart(product_id):
    cart=session.get("cart",{}); cart.pop(str(product_id),None); session["cart"]=cart
    return redirect(url_for("cart"))

@app.route("/register",methods=["GET","POST"])
def register():
    if request.method=="POST":
        name=request.form.get("name","").strip(); email=request.form.get("email","").strip().lower()
        phone=request.form.get("phone","").strip(); pw=request.form.get("password","")
        if not name or not email or len(pw)<8: flash("Enter your name, a valid email and a password of at least 8 characters.")
        else:
            try:
                with db() as c: c.execute("INSERT INTO users(name,email,phone,password,created) VALUES(?,?,?,?,?)",(name,email,phone,generate_password_hash(pw),datetime.now().isoformat()))
                flash("Account created. Please log in."); return redirect(url_for("login"))
            except sqlite3.IntegrityError: flash("An account with that email already exists.")
    return render_template("register.html")

@app.route("/login",methods=["GET","POST"])
def login():
    if request.method=="POST":
        email=request.form.get("email","").strip().lower()
        with db() as c: u=c.execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
        if u and check_password_hash(u["password"],request.form.get("password","")):
            session["user"]={"id":u["id"],"name":u["name"],"email":u["email"]}
            return redirect(request.args.get("next") or url_for("account"))
        flash("Incorrect email or password.")
    return render_template("login.html")

@app.get("/logout")
def logout():
    session.pop("user",None); session.pop("admin",None); flash("You have been logged out.")
    return redirect(url_for("home"))

@app.get("/account")
def account():
    if not session.get("user"): return redirect(url_for("login",next=url_for("account")))
    return render_template("account.html")

@app.get("/my-orders")
def my_orders():
    if not session.get("user"): return redirect(url_for("login",next=url_for("my_orders")))
    with db() as c: orders=c.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC",(session["user"]["id"],)).fetchall()
    return render_template("my_orders.html",orders=orders)

@app.route("/checkout",methods=["GET","POST"])
def checkout():
    if not session.get("user"): return redirect(url_for("login",next=url_for("checkout")))
    items=[]; total=0
    with db() as c:
        for pid,qty in session.get("cart",{}).items():
            p=c.execute("SELECT * FROM products WHERE id=? AND active=1",(int(pid),)).fetchone()
            if p and int(qty)>0 and p["stock"]>=int(qty):
                sub=p["price"]*int(qty); total+=sub; items.append((p,int(qty),sub))
    if not items: flash("Your cart is empty or an item is out of stock."); return redirect(url_for("cart"))
    if request.method=="POST":
        f=request.form
        required=["full_name","phone","address","city","province"]
        if any(not f.get(k,"").strip() for k in required): flash("Please complete all required delivery details.")
        else:
            with db() as c:
                cur=c.execute("INSERT INTO orders(user_id,full_name,email,phone,address,city,province,notes,total,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (session["user"]["id"],f["full_name"].strip(),session["user"]["email"],f["phone"].strip(),f["address"].strip(),f["city"].strip(),f["province"],f.get("notes","").strip(),total,datetime.now().isoformat()))
                oid=cur.lastrowid
                for p,q,sub in items:
                    c.execute("INSERT INTO order_items(order_id,product_id,product_name,price,quantity) VALUES(?,?,?,?,?)",(oid,p["id"],p["name"],p["price"],q))
                    c.execute("UPDATE products SET stock=stock-? WHERE id=?",(q,p["id"]))
            session["cart"]={}; session["last_order"]=oid
            return redirect(url_for("order_success",order_id=oid))
    return render_template("checkout.html",items=items,total=total)

@app.get("/order-success/<int:order_id>")
def order_success(order_id):
    if not session.get("user"): return redirect(url_for("login"))
    with db() as c: order=c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,session["user"]["id"])).fetchone()
    if not order: abort(404)
    return render_template("order_success.html",order=order)

@app.route("/contact",methods=["GET","POST"])
def contact():
    if request.method=="POST":
        flash("Thank you. Your message has been received (demo form).")
        return redirect(url_for("contact"))
    return render_template("contact.html")

@app.get("/about")
def about(): return render_template("about.html")

@app.route("/admin/login",methods=["GET","POST"])
def admin_login():
    if request.method=="POST":
        email=request.form.get("email","").lower().strip()
        with db() as c: u=c.execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
        if u and check_password_hash(u["password"],request.form.get("password","")) and email==os.environ.get("ADMIN_EMAIL","mudaunduvho@admin").lower():
            session["admin"]=True; return redirect(url_for("admin_dashboard"))
        flash("Invalid administrator credentials.")
    return render_template("admin/login.html")

@app.get("/admin/logout")
def admin_logout(): session.pop("admin",None); return redirect(url_for("admin_login"))

@app.get("/admin")
@app.get("/admin/dashboard")
@admin_required
def admin_dashboard():
    with db() as c:
        stats={"products":c.execute("SELECT COUNT(*) FROM products WHERE active=1").fetchone()[0],"orders":c.execute("SELECT COUNT(*) FROM orders").fetchone()[0],"customers":c.execute("SELECT COUNT(*) FROM users WHERE email != ?",(os.environ.get("ADMIN_EMAIL","admin@romex.co.za").lower(),)).fetchone()[0],"visitors":c.execute("SELECT COUNT(DISTINCT visitor) FROM visits").fetchone()[0]}
        orders=c.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 8").fetchall()
    return render_template("admin/dashboard.html",stats=stats,orders=orders)

@app.get("/admin/products")
@admin_required
def admin_products():
    with db() as c: products=c.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
    return render_template("admin/products.html",products=products)

@app.route("/admin/products/add",methods=["GET","POST"])
@admin_required
def admin_add_product():
    if request.method=="POST":
        f=request.form; name=f.get("name","").strip()
        try: price=float(f.get("price",0)); stock=int(f.get("stock",0))
        except ValueError: price=-1; stock=-1
        if not name or price<0 or stock<0: flash("Enter valid product details.")
        else:
            image="Shop1.jpeg"; file=request.files.get("image")
            if file and file.filename:
                ext=os.path.splitext(secure_filename(file.filename))[1].lower()
                if ext not in [".jpg",".jpeg",".png",".webp"]: flash("Use JPG, PNG or WEBP image.")
                else:
                    filename=secrets.token_hex(8)+ext; file.save(os.path.join(UPLOAD,filename)); image="uploads/"+filename
            with db() as c: c.execute("INSERT INTO products(name,description,category,price,stock,image,created) VALUES(?,?,?,?,?,?,?)",(name,f.get("description",""),f.get("category","More"),price,stock,image,datetime.now().isoformat()))
            flash("Product added."); return redirect(url_for("admin_products"))
    return render_template("admin/product_form.html",product=None)

@app.route("/admin/products/<int:pid>/edit",methods=["GET","POST"])
@admin_required
def admin_edit_product(pid):
    with db() as c: p=c.execute("SELECT * FROM products WHERE id=?",(pid,)).fetchone()
    if not p: abort(404)
    if request.method=="POST":
        f=request.form
        try: price=float(f.get("price",0)); stock=int(f.get("stock",0))
        except ValueError: price=-1; stock=-1
        if not f.get("name","").strip() or price<0 or stock<0: flash("Check the product details.")
        else:
            image=p["image"]; file=request.files.get("image")
            if file and file.filename:
                ext=os.path.splitext(secure_filename(file.filename))[1].lower()
                if ext in [".jpg",".jpeg",".png",".webp"]:
                    filename=secrets.token_hex(8)+ext; file.save(os.path.join(UPLOAD,filename)); image="uploads/"+filename
            with db() as c: c.execute("UPDATE products SET name=?,description=?,category=?,price=?,stock=?,image=?,active=? WHERE id=?",(f["name"].strip(),f.get("description",""),f.get("category","More"),price,stock,image,1 if f.get("active")=="on" else 0,pid))
            flash("Product updated."); return redirect(url_for("admin_products"))
    return render_template("admin/product_form.html",product=p)

@app.post("/admin/products/<int:pid>/delete")
@admin_required
def admin_delete_product(pid):
    with db() as c: c.execute("UPDATE products SET active=0 WHERE id=?",(pid,))
    flash("Product removed from the shop."); return redirect(url_for("admin_products"))

@app.get("/admin/orders")
@admin_required
def admin_orders():
    with db() as c: orders=c.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    return render_template("admin/orders.html",orders=orders)

@app.post("/admin/orders/<int:oid>/status")
@admin_required
def admin_order_status(oid):
    status=request.form.get("status")
    if status not in ["Pending","Processing","Shipped","Completed","Cancelled"]: abort(400)
    with db() as c: c.execute("UPDATE orders SET status=? WHERE id=?",(status,oid))
    flash("Order status updated."); return redirect(url_for("admin_orders"))

@app.get("/admin/customers")
@admin_required
def admin_customers():
    with db() as c: users=c.execute("SELECT id,name,email,phone,created FROM users WHERE email != ? ORDER BY id DESC",(os.environ.get("ADMIN_EMAIL","admin@romex.co.za").lower(),)).fetchall()
    return render_template("admin/customers.html",users=users)

@app.get("/admin/analytics")
@admin_required
def admin_analytics():
    with db() as c:
        total=c.execute("SELECT COUNT(DISTINCT visitor) FROM visits").fetchone()[0]
        daily=c.execute("SELECT visited,COUNT(DISTINCT visitor) n FROM visits GROUP BY visited ORDER BY visited DESC LIMIT 14").fetchall()
    return render_template("admin/analytics.html",total=total,daily=daily)

@app.get("/admin/reports")
@admin_required
def admin_reports():
    with db() as c:
        revenue=c.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE status!='Cancelled'").fetchone()[0]
        count=c.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    return render_template("admin/reports.html",revenue=revenue,count=count)

@app.get("/admin/settings")
@admin_required
def admin_settings(): return render_template("admin/settings.html")

@app.errorhandler(404)
def not_found(e): return render_template("error.html",code=404,message="The page or item you requested was not found."),404

init_db()

if __name__=="__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG","0")=="1",host="127.0.0.1",port=int(os.environ.get("PORT",5000)))
