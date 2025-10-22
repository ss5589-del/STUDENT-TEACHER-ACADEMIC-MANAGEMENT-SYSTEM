# app.py
import streamlit as st
from pymongo import MongoClient, errors
from bson.objectid import ObjectId
from datetime import datetime
import hashlib
import pandas as pd

# ---------- Configuration ----------
MONGODB_URI = "mongodb+srv://portalUser:Test@cluster0.edclxi9.mongodb.net/course_portal?retryWrites=true&w=majority"
DB_NAME = "course_portal"

# Alias for rerun
rerun = st.rerun

# ---------- Utilities ----------
def fmt_dt(dt):
    if dt is None:
        return "-"
    if isinstance(dt, datetime):
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    try:
        # Sometimes stored as string
        parsed = datetime.fromisoformat(str(dt))
        return parsed.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(dt)

def hash_password(pw: str) -> str:
    return hashlib.sha256(pw.encode("utf-8")).hexdigest()

# ---------- DB helpers ----------
@st.cache_resource(show_spinner=False)
def get_client(uri: str):
    uri = uri.strip()
    return MongoClient(uri, serverSelectionTimeoutMS=10000)  # 10s timeout

def try_connect():
    try:
        client = get_client(MONGODB_URI)
        client.server_info()  # validate connectivity
        db = client[DB_NAME]
        users = db["users"]
        requests = db["course_requests"]
        return client, db, users, requests, None
    except Exception as e:
        return None, None, None, None, e

# ---------- CRUD helpers ----------
def register_user(users_coll, username, password, role):
    username = (username or "").strip()
    if not username:
        return False, "Username cannot be empty."
    if not password:
        return False, "Password cannot be empty."
    try:
        existing = users_coll.find_one({"username": username})
    except Exception as e:
        return False, "DB error: " + str(e)
    if existing:
        return False, "User already exists."
    doc = {
        "username": username,
        "password": hash_password(password),
        "type": role,
        "createdAt": datetime.utcnow()
    }
    try:
        users_coll.insert_one(doc)
        return True, None
    except Exception as e:
        return False, str(e)

def login_user(users_coll, username, password):
    if not username or not password:
        return None, "Enter username and password."
    try:
        user = users_coll.find_one({"username": username})
    except Exception as e:
        return None, "DB error: " + str(e)
    if not user:
        return None, "Invalid credentials."
    stored = user.get("password", "")
    hashed_input = hash_password(password)

    # Case 1: stored is hashed and matches input's hash
    if stored == hashed_input:
        return user, None

    # Case 2: stored appears to be plaintext and matches the raw input
    if stored == password:
        # Migrate to hash
        try:
            users_coll.update_one({"_id": user["_id"]}, {"$set": {"password": hashed_input}})
            user["password"] = hashed_input
        except Exception:
            print("Warning: failed to migrate plaintext password for user", username)
        return user, None

    return None, "Invalid credentials."

def change_password(users_coll, username, current_password, new_password):
    if not new_password:
        return False, "New password cannot be empty."
    user = users_coll.find_one({"username": username})
    if not user:
        return False, "User not found."
    stored = user.get("password", "")
    hashed_current = hash_password(current_password)
    # Accept plaintext match or hashed match
    if stored == current_password or stored == hashed_current:
        try:
            users_coll.update_one({"_id": user["_id"]}, {"$set": {"password": hash_password(new_password)}})
            return True, None
        except Exception as e:
            return False, "Failed to update password: " + str(e)
    else:
        return False, "Current password is incorrect."

# ---------- Pages: Student, Teacher, Admin ----------
def student_page(db, user):
    st.title("Student Dashboard")
    st.markdown(f"*Welcome, {user['username']}*")

    # Sidebar quick actions/counts shown elsewhere; continue
    try:
        teachers = list(db["users"].find({"type": "Teacher"}))
    except Exception as e:
        st.error("Failed to load teachers: " + str(e))
        teachers = []
    teacher_names = [t["username"] for t in teachers]

    if not teacher_names:
        st.info("No teachers registered yet.")
    else:
        sel_teacher = st.selectbox("Select a teacher to apply to", ["-- select --"] + teacher_names)
        if st.button("Apply for Research Practice Course"):
            if sel_teacher == "-- select --":
                st.warning("Select a teacher first.")
            else:
                req = {
                    "studentName": user["username"],
                    "teacherName": sel_teacher,
                    "course": "Requested Course",
                    "isApproved": False,
                    "createdAt": datetime.utcnow()
                }
                try:
                    db["course_requests"].insert_one(req)
                    st.success(f"Request sent to {sel_teacher}")
                except Exception as e:
                    st.error("Failed to send request: " + str(e))
                rerun()

    st.markdown("---")
    st.subheader("Your Requests")

    try:
        rows = list(db["course_requests"].find({"studentName": user["username"]}).sort("createdAt", -1))
    except Exception as e:
        st.error("Failed to load requests: " + str(e))
        rows = []

    if not rows:
        st.write("No requests yet.")
    else:
        for r in rows:
            rid = r.get("_id")
            status = "✅ Approved" if r.get("isApproved") else "⏳ Pending"
            st.markdown(f"{r.get('course')}** — Teacher: *{r.get('teacherName')}* — {status} — {fmt_dt(r.get('createdAt'))}")
            cols = st.columns([1,1,6])
            if not r.get("isApproved"):
                if cols[0].button("Cancel", key=f"cancel_{rid}"):
                    try:
                        db["course_requests"].delete_one({"_id": rid})
                        st.info("Request cancelled.")
                    except Exception as e:
                        st.error("Failed to cancel: " + str(e))
                    rerun()
            if cols[1].button("Details", key=f"detail_{rid}"):
                st.write("Request ID:", str(rid))
                st.write("Created at:", fmt_dt(r.get("createdAt")))

def teacher_page(db, user):
    st.title("Teacher Dashboard")
    st.markdown(f"*Welcome, Prof. {user['username']}*")
    st.markdown("### Requests assigned to you")

    filter_choice = st.selectbox("Filter", ["All", "Pending", "Approved"], key="teacher_filter")
    query = {"teacherName": user["username"]}
    if filter_choice == "Pending":
        query["isApproved"] = False
    elif filter_choice == "Approved":
        query["isApproved"] = True

    try:
        cursor = list(db["course_requests"].find(query).sort("createdAt", 1))
    except Exception as e:
        st.error("Failed to load requests: " + str(e))
        cursor = []

    if not cursor:
        st.write("No requests found.")
        return

    for r in cursor:
        rid = r.get("_id")
        approved = r.get("isApproved", False)
        st.markdown(f"*Student:* {r.get('studentName')}  | Course: *{r.get('course')}*  | Status: {'Approved' if approved else 'Pending'}")
        c1, c2, c3 = st.columns([1,1,6])
        if not approved and c1.button("Approve", key=f"approve_{rid}"):
            try:
                db["course_requests"].update_one({"_id": rid}, {"$set": {"isApproved": True}})
                st.success(f"Approved {r.get('studentName')}")
            except Exception as e:
                st.error("Failed to approve: " + str(e))
            rerun()
        if c2.button("Delete", key=f"delete_{rid}"):
            try:
                db["course_requests"].delete_one({"_id": rid})
                st.info("Deleted request")
            except Exception as e:
                st.error("Failed to delete: " + str(e))
            rerun()
        if c3.button("View ID", key=f"viewid_{rid}"):
            st.write("Request ID:", str(rid))
            st.write("Created at:", fmt_dt(r.get("createdAt")))
        st.markdown("---")

def admin_page(db, user):
    st.title("Admin Dashboard")
    st.markdown(f"*Admin: {user['username']}*")
    st.subheader("Registered Users (manage below)")

    try:
        users = list(db["users"].find().sort("createdAt", -1))
    except Exception as e:
        st.error("Failed to load users: " + str(e))
        users = []

    if not users:
        st.write("No users.")
        return

    df = pd.DataFrame([{"_id": str(u["_id"]), "username": u["username"], "type": u.get("type"), "createdAt": fmt_dt(u.get("createdAt"))} for u in users])
    st.dataframe(df, use_container_width=True)

    st.markdown("### Manage user")
    sel = st.selectbox("Select user", ["-- select --"] + [u["username"] for u in users], key="admin_select_user")
    if sel and sel != "-- select --":
        target = db["users"].find_one({"username": sel})
        st.write("Username:", target["username"])
        st.write("Role:", target.get("type"))
        st.write("Created:", fmt_dt(target.get("createdAt")))
        if target["username"] == user["username"]:
            st.info("You cannot delete or demote yourself from this interface.")
        else:
            col1, col2, col3 = st.columns([1,1,1])
            if col1.button("Promote → Teacher", key=f"promote_{sel}"):
                try:
                    db["users"].update_one({"username": sel}, {"$set": {"type": "Teacher"}})
                    st.success(f"{sel} promoted to Teacher.")
                except Exception as e:
                    st.error("Failed to promote: " + str(e))
                rerun()
            if col2.button("Demote → Student", key=f"demote_{sel}"):
                try:
                    db["users"].update_one({"username": sel}, {"$set": {"type": "Student"}})
                    st.success(f"{sel} demoted to Student.")
                except Exception as e:
                    st.error("Failed to demote: " + str(e))
                rerun()
            if col3.button("Delete User", key=f"deluser_{sel}"):
                try:
                    db["users"].delete_one({"username": sel})
                    st.info(f"Deleted user {sel}")
                    # optionally delete their requests too
                    db["course_requests"].delete_many({"studentName": sel})
                except Exception as e:
                    st.error("Failed to delete user: " + str(e))
                rerun()

    st.markdown("---")
    if st.button("Export users CSV"):
        csv = df.to_csv(index=False).encode("utf-8")
        st.download_button("Download CSV", csv, "users.csv", "text/csv")

# ---------- Profile page ----------
def profile_page(db, user):
    st.title("Profile")
    st.write("Username:", user["username"])
    st.write("Role:", user.get("type"))
    st.write("Account created:", fmt_dt(user.get("createdAt")))
    st.markdown("---")
    st.subheader("Change password")
    current = st.text_input("Current password", type="password", key="profile_current")
    newp = st.text_input("New password", type="password", key="profile_new")
    if st.button("Change password"):
        ok, err = change_password(db["users"], user["username"], current, newp)
        if ok:
            st.success("Password changed successfully.")
            rerun()
        else:
            st.error(err)

# ---------- Sidebar status / navigation ----------
def show_sidebar_stats(db):
    st.sidebar.title("Status")
    try:
        total_users = db["users"].count_documents({})
        pending = db["course_requests"].count_documents({"isApproved": False})
        approved = db["course_requests"].count_documents({"isApproved": True})
    except Exception as e:
        st.sidebar.error("Failed to load counts: " + str(e))
        return
    st.sidebar.markdown(f"- *Users:* {total_users}")
    st.sidebar.markdown(f"- *Pending requests:* {pending}")
    st.sidebar.markdown(f"- *Approved requests:* {approved}")
    st.sidebar.markdown("---")

# ---------- App entry ----------
st.set_page_config(page_title="Course Portal", layout="centered")
st.title("Course Portal (Streamlit)")

client, db, users_coll, requests_coll, conn_error = try_connect()
if conn_error:
    st.error("Cannot connect to MongoDB Atlas.")
    st.write("Reason:", str(conn_error))
    st.write("Check MONGODB_URI and Atlas Network Access.")
    st.stop()

# session state init
if "role_selected" not in st.session_state:
    st.session_state["role_selected"] = None
if "user" not in st.session_state:
    st.session_state["user"] = None
if "page" not in st.session_state:
    st.session_state["page"] = "home"

# Sidebar
show_sidebar_stats(db)
if st.session_state.get("user"):
    st.sidebar.markdown(f"Logged in as *{st.session_state['user']['username']}* ({st.session_state['user'].get('type')})")
    if st.sidebar.button("Profile"):
        st.session_state["page"] = "profile"
        rerun()
    if st.sidebar.button("Logout"):
        st.session_state["user"] = None
        st.session_state["role_selected"] = None
        st.session_state["page"] = "home"
        st.success("Logged out")
        rerun()

# Linear flow (home)
if st.session_state["page"] == "home":
    if st.session_state["role_selected"] is None:
        st.info("Please select who you are to continue:")
        col1, col2, col3 = st.columns(3)
        if col1.button("Student"):
            st.session_state["role_selected"] = "Student"
            rerun()
        if col2.button("Teacher"):
            st.session_state["role_selected"] = "Teacher"
            rerun()
        if col3.button("Admin"):
            st.session_state["role_selected"] = "Admin"
            rerun()
        st.stop()

    role = st.session_state["role_selected"]
    st.markdown(f"### You selected: *{role}*")
    st.write("Choose an action:")

    action = st.selectbox("Action", ["Login", "Register"], key="action_choice")

    if action == "Login":
        st.subheader("Login")
        login_username = st.text_input("Username", key="login_user")
        login_password = st.text_input("Password", type="password", key="login_pw")
        if st.button("Login"):
            user_doc, err = login_user(users_coll, login_username.strip(), login_password)
            if err:
                st.warning(err)
            else:
                if user_doc.get("type", "").lower() != role.lower():
                    st.warning(f"This account is not a {role}. Try selecting the correct role or register as {role}.")
                else:
                    st.session_state["user"] = user_doc
                    st.session_state["page"] = "dashboard"
                    st.success("Logged in successfully — redirecting to dashboard...")
                    rerun()

    elif action == "Register":
        st.subheader("Register")
        reg_username = st.text_input("Username", key="reg_user")
        reg_password = st.text_input("Password", type="password", key="reg_pw")
        if st.button("Register"):
            ok, err = register_user(users_coll, reg_username.strip(), reg_password, role)
            if ok:
                st.success("Registration successful — you are now logged in.")
                user_doc = users_coll.find_one({"username": reg_username.strip()})
                st.session_state["user"] = user_doc
                st.session_state["page"] = "dashboard"
                rerun()
            else:
                st.warning(err)

# Dashboard and other pages
elif st.session_state["page"] == "dashboard":
    if not st.session_state.get("user"):
        st.warning("You must log in first.")
        st.session_state["page"] = "home"
        rerun()
    user = st.session_state["user"]
    typ = user.get("type", "Student").lower()
    if typ == "student":
        student_page(db, user)
    elif typ == "teacher":
        teacher_page(db, user)
    elif typ == "admin":
        admin_page(db, user)
    else:
        st.info("Unknown role: " + str(typ))

elif st.session_state["page"] == "profile":
    if not st.session_state.get("user"):
        st.warning("You must log in first.")
        st.session_state["page"] = "home"
        rerun()
    profile_page(db, st.session_state["user"])