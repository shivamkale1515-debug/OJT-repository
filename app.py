from flask import Flask, render_template, request, redirect, session, url_for, flash
import psycopg2
import psycopg2.extras

app = Flask(__name__)
app.secret_key = 'secret_key_for_session'  # Change this to a random secret key

# --- DATABASE CONFIGURATION ---
DB_HOST = "localhost"
DB_NAME = "movie_db"
DB_USER = "postgres"
DB_PASS = "root"  # <--- IMPORTANT: CHANGE THIS TO YOUR ACTUAL PASSWORD

def get_db_connection():
    try:
        conn = psycopg2.connect(host=DB_HOST, database=DB_NAME, user=DB_USER, password=DB_PASS)
        return conn
    except Exception as e:
        print(f"Database Connection Error: {e}")
        return None

# ==========================================
# 1. AUTHENTICATION (Login / Register)
# ==========================================

@app.route('/')
def home():
    # If user is already logged in, send them to dashboard
    if 'user_id' in session: 
        return redirect(url_for('dashboard'))
    return render_template('login.html')

@app.route('/login', methods=['POST'])
def login():
    email = request.form['email']
    password = request.form['password']
    
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    
    # Check if user exists
    cur.execute("SELECT * FROM users WHERE email = %s AND password = %s", (email, password))
    user = cur.fetchone()
    
    cur.close()
    conn.close()
    
    if user:
        session['user_id'] = user['user_id']
        session['name'] = user['name']
        session['is_admin'] = user['is_admin']
        
        if user['is_admin']:
            return redirect(url_for('admin_dashboard'))
        return redirect(url_for('dashboard'))
    else:
        flash('Invalid Email or Password')
        return redirect(url_for('home'))

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        # identity can be either username or email
        identity = request.form['identity']
        password = request.form['password']
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        # Querying the new 'admins' table
        cur.execute("SELECT * FROM admins WHERE (email = %s OR username = %s) AND password_hash = %s AND is_active = TRUE", (identity, identity, password))
        admin = cur.fetchone()
        cur.close()
        conn.close()
        
        if admin:
            session['user_id'] = admin['id']
            session['name'] = admin['first_name'] if admin['first_name'] else admin['username']
            session['is_admin'] = True
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid Admin Credentials or Account Inactive.')
            return redirect(url_for('admin_login'))
            
    return render_template('admin_login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']
        
        conn = get_db_connection()
        cur = conn.cursor()
        try:
            cur.execute("INSERT INTO users (name, email, password) VALUES (%s, %s, %s)", (name, email, password))
            conn.commit()
            flash('Registration Successful! Please Login.')
            return redirect(url_for('home'))
        except Exception as e:
            flash('Email already exists!')
        finally:
            cur.close()
            conn.close()
            
    return render_template('register.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('home'))

# ==========================================
# 2. MAIN DASHBOARD & BOOKING
# ==========================================

@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session: return redirect(url_for('home'))
    
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    
    # Fetch all shows that have movies linked and are NOT upcoming (Running Shows)
    query_running = """
        SELECT s.show_id, m.movie_id, m.title, m.language, s.theatre_name, s.show_time, s.price, s.available_seats, m.likes, m.poster_path
        FROM shows s
        JOIN movies m ON s.movie_id = m.movie_id
        WHERE m.is_upcoming = FALSE
        ORDER BY s.show_time
    """
    cur.execute(query_running)
    shows = cur.fetchall()
    
    # Fetch Upcoming Movies (where is_upcoming is TRUE)
    query_upcoming = """
        SELECT movie_id, title, language, likes, poster_path 
        FROM movies 
        WHERE is_upcoming = TRUE
        ORDER BY movie_id DESC
    """
    cur.execute(query_upcoming)
    upcoming_movies = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return render_template('dashboard.html', shows=shows, upcoming_movies=upcoming_movies, name=session['name'])
# --- REPLACEMENT CODE STARTS HERE ---

# Step 1: User selects seats -> Calculates Price -> Sends to Payment Page
@app.route('/book/<int:show_id>', methods=['GET', 'POST'])
def book_ticket(show_id):
    if 'user_id' not in session: return redirect(url_for('home'))
    
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    
    # Get show details
    cur.execute("""
        SELECT s.*, m.title FROM shows s 
        JOIN movies m ON s.movie_id = m.movie_id 
        WHERE show_id = %s""", (show_id,))
    show_details = cur.fetchone()

    # --- NEW: Fetch Taken Seats ---
    cur.execute("SELECT seat_numbers FROM bookings WHERE show_id = %s", (show_id,))
    bookings = cur.fetchall()
    
    taken_seats = []
    for booking in bookings:
        if booking['seat_numbers']:
            taken_seats.extend(booking['seat_numbers'].split(','))
    
    conn.close()

    if request.method == 'POST':
        seats_req = int(request.form['seats'])
        seat_numbers = request.form['seat_numbers']  # "A1,A2"
        
        # Validation
        if show_details['available_seats'] >= seats_req:
            total_price = show_details['price'] * seats_req
            return render_template('payment.html', 
                                   show_id=show_id, 
                                   seats=seats_req, 
                                   total_amount=total_price,
                                   movie_title=show_details['title'],
                                   seat_numbers=seat_numbers)
        else:
            flash("Not enough seats available!")

    return render_template('booking.html', show=show_details, taken_seats=taken_seats)


# Step 2: User clicks "Pay" -> We verify -> Save to Database
@app.route('/confirm_payment', methods=['POST'])
def confirm_payment():
    if 'user_id' not in session: return redirect(url_for('home'))

    # Retrieve the data passed from the hidden fields
    show_id = int(request.form['show_id'])
    seats = int(request.form['seats'])
    total_amount = float(request.form['total_amount'])
    seat_numbers = request.form['seat_numbers']

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        # NOW we save the booking with SPECIFIC SEATS
        cur.execute("""
            INSERT INTO bookings (user_id, show_id, seats_booked, total_amount, seat_numbers)
            VALUES (%s, %s, %s, %s, %s)
        """, (session['user_id'], show_id, seats, total_amount, seat_numbers))
        
        # Update seat count
        cur.execute("UPDATE shows SET available_seats = available_seats - %s WHERE show_id = %s", (seats, show_id))
        
        conn.commit()
        return render_template('success.html', amount=total_amount, seats=seats, seat_numbers=seat_numbers)
    
    except Exception as e:
        conn.rollback()
        print("Payment Error:", e)
        flash("Payment failed. Please try again.")
        return redirect(url_for('dashboard'))
    
    finally:
        conn.close()
        
# --- REPLACEMENT CODE ENDS HERE ---

# ==========================================
# 3. USER: MY BOOKINGS & CANCELLATION
# ==========================================

@app.route('/my_bookings')
def my_bookings():
    if 'user_id' not in session: return redirect(url_for('home'))
    
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    
    # Get bookings for the logged-in user
    cur.execute("""
        SELECT b.booking_id, m.title, s.theatre_name, s.show_time, 
               b.seats_booked, b.total_amount, b.seat_numbers
        FROM bookings b
        JOIN shows s ON b.show_id = s.show_id
        JOIN movies m ON s.movie_id = m.movie_id
        WHERE b.user_id = %s
        ORDER BY b.booking_date DESC
    """, (session['user_id'],))
    
    bookings = cur.fetchall()
    cur.close()
    conn.close()
    
    return render_template('my_bookings.html', bookings=bookings)

@app.route('/cancel/<int:booking_id>', methods=['POST'])
def cancel_booking(booking_id):
    if 'user_id' not in session: return redirect(url_for('home'))
    
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    
    try:
        # Get booking info to know how many seats to refund
        cur.execute("SELECT show_id, seats_booked FROM bookings WHERE booking_id = %s AND user_id = %s", 
                    (booking_id, session['user_id']))
        booking = cur.fetchone()
        
        if booking:
            # 1. Add seats back to the show
            cur.execute("UPDATE shows SET available_seats = available_seats + %s WHERE show_id = %s", 
                        (booking['seats_booked'], booking['show_id']))
            
            # 2. Delete the booking record
            cur.execute("DELETE FROM bookings WHERE booking_id = %s", (booking_id,))
            
            conn.commit()
            flash('Booking cancelled successfully. Seats refunded.')
        else:
            flash('Booking not found.')
            
    except Exception as e:
        conn.rollback()
        flash('Error cancelling booking.')
    finally:
        cur.close()
        conn.close()
        
    return redirect(url_for('my_bookings'))

# ==========================================
# 4. ADMIN: MANAGE SYSTEM
# ==========================================
@app.route('/like/<int:movie_id>')
def like_movie(movie_id):
    if 'user_id' not in session: return redirect(url_for('home'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE movies SET likes = likes + 1 WHERE movie_id = %s", (movie_id,))
    conn.commit()
    conn.close()
    
    return redirect(url_for('dashboard'))


@app.route('/admin/dashboard')
def admin_dashboard():
    if 'user_id' not in session or not session.get('is_admin'):
        flash("Unauthorized access!")
        return redirect(url_for('admin_login'))
    
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    
    # 1. Fetch Users
    cur.execute("SELECT user_id, name, email, is_admin FROM users ORDER BY user_id")
    users = cur.fetchall()
    
    # 2. Fetch Shows (Running Shows)
    cur.execute("""
        SELECT s.show_id, m.title, s.theatre_name, s.show_time, s.available_seats, s.price 
        FROM shows s 
        JOIN movies m ON s.movie_id = m.movie_id 
        ORDER BY s.show_time
    """)
    shows = cur.fetchall()
    
    # 3. Fetch All Bookings
    cur.execute("""
        SELECT b.booking_id, u.name as user_name, m.title, s.show_time, 
               b.seats_booked, b.total_amount, b.booking_date
        FROM bookings b
        JOIN users u ON b.user_id = u.user_id
        JOIN shows s ON b.show_id = s.show_id
        JOIN movies m ON s.movie_id = m.movie_id
        ORDER BY b.booking_date DESC
    """)
    all_bookings = cur.fetchall()
    
    # 4. Financial Summary (Transactions)
    cur.execute("SELECT SUM(total_amount) as total_revenue, COUNT(*) as total_count FROM bookings")
    stats = cur.fetchone()

    # 5. Fetch all movies for management
    cur.execute("SELECT movie_id, title, language, likes, poster_path, is_upcoming FROM movies ORDER BY title")
    movies = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return render_template('admin_dashboard.html', 
                          users=users, 
                          shows=shows, 
                          bookings=all_bookings, 
                          stats=stats,
                          movies=movies)

@app.route('/admin/add_movie', methods=['POST'])
def add_movie():
    if 'user_id' not in session or not session.get('is_admin'):
        flash("Admin session required.")
        return redirect(url_for('admin_login'))
    
    try:
        title = request.form['title']
        language = request.form['language']
        poster_path = request.form['poster_path']
        is_upcoming = 'is_upcoming' in request.form
        
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO movies (title, language, poster_path, is_upcoming) 
            VALUES (%s, %s, %s, %s)
        """, (title, language, poster_path, is_upcoming))
        conn.commit()
        cur.close()
        conn.close()
        flash('New movie added successfully!')
    except Exception as e:
        print(f"Movie Insertion Error: {e}")
        flash(f'Error adding movie: {str(e)}')
    
    return redirect(url_for('admin_dashboard') + '#movies')

@app.route('/admin/delete_movie/<int:movie_id>', methods=['POST'])
def delete_movie(movie_id):
    if 'user_id' not in session or not session.get('is_admin'):
        flash("Admin session required.")
        return redirect(url_for('admin_login'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM movies WHERE movie_id = %s", (movie_id,))
        conn.commit()
        flash('Movie deleted successfully!')
    except Exception as e:
        conn.rollback()
        print(f"Movie Deletion Error: {e}")
        flash(f'Error deleting movie. Check if it has active shows.')
    finally:
        cur.close()
        conn.close()
    
    return redirect(url_for('admin_dashboard') + '#movies')

@app.route('/admin/add_show', methods=['POST'])
def add_show():
    if 'user_id' not in session or not session.get('is_admin'):
        flash("Admin session required.")
        return redirect(url_for('admin_login'))
    
    try:
        movie_id = int(request.form['movie_id'])
        theatre_name = request.form['theatre_name']
        show_time = request.form['show_time']
        price = float(request.form['price'])
        available_seats = int(request.form['available_seats'])
        
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO shows (movie_id, theatre_name, show_time, price, available_seats) 
            VALUES (%s, %s, %s, %s, %s)
        """, (movie_id, theatre_name, show_time, price, available_seats))
        conn.commit()
        cur.close()
        conn.close()
        flash('New show added successfully!')
    except ValueError:
        flash('Invalid data format. Please check numbers/prices.')
    except Exception as e:
        print(f"Show Insertion Error: {e}")
        flash(f'Error adding show: {str(e)}')
    
    return redirect(url_for('admin_dashboard') + '#shows')

@app.route('/admin/delete_show/<int:show_id>', methods=['POST'])
def delete_show(show_id):
    if 'user_id' not in session or not session.get('is_admin'):
        flash("Admin session required.")
        return redirect(url_for('admin_login'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM shows WHERE show_id = %s", (show_id,))
        conn.commit()
        flash('Show deleted successfully!')
    except Exception as e:
        conn.rollback()
        print(f"Show Deletion Error: {e}")
        flash(f'Error deleting show. Check if it has active bookings.')
    finally:
        cur.close()
        conn.close()
    
    return redirect(url_for('admin_dashboard') + '#shows')

@app.route('/admin/bookings')
def view_bookings():
    # Redirect to the new unified dashboard section
    return redirect(url_for('admin_dashboard') + '#bookings')

if __name__ == '__main__':
    app.run(debug=True)

