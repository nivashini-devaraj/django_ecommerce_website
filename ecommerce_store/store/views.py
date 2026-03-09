from decimal import Decimal
from io import BytesIO

import razorpay
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, authenticate, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404

from .forms import RegisterForm
from .models import Category, Product, Order, OrderItem, Wishlist

def cart_count(request):
    cart = request.session.get('cart', {})
    count = sum(cart.values())
    return {'cart_count': count}


def home(request, slug=None):
    categories = Category.objects.all()
    products = Product.objects.all()
    query = request.GET.get('q', '')

    if slug:
        category = get_object_or_404(Category, slug=slug)
        products = products.filter(category=category)

    if query:
        products = products.filter(
            Q(name__icontains=query) | Q(description__icontains=query)
        )

    wishlist_products = []

    if request.user.is_authenticated:
        wishlist_products = Wishlist.objects.filter(user=request.user)\
                           .values_list('product_id', flat=True)

    return render(request, 'store/home.html', {
        'categories': categories,
        'products': products,
        'query': query,
        'wishlist_products': wishlist_products
    })

def register_view(request):
    if request.user.is_authenticated:
        return redirect('home')

    form = RegisterForm(request.POST or None)
    if request.method == 'POST':
        if form.is_valid():
            user = User.objects.create_user(
                username=form.cleaned_data['username'],
                email=form.cleaned_data['email'],
                password=form.cleaned_data['password']
            )
            login(request, user)
            messages.success(request, 'Registration successful.')
            return redirect('home')

    return render(request, 'store/register.html', {'form': form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect('home')

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')

        user = authenticate(request, username=username, password=password)
        if user:
            login(request, user)
            messages.success(request, 'Login successful.')
            return redirect('home')
        else:
            messages.error(request, 'Invalid username or password.')

    return render(request, 'store/login.html')


def logout_view(request):
    logout(request)
    messages.success(request, 'Logged out successfully.')
    return redirect('home')


def add_to_cart(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    cart = request.session.get('cart', {})

    product_id_str = str(product_id)
    if product_id_str in cart:
        cart[product_id_str] += 1
    else:
        cart[product_id_str] = 1

    request.session['cart'] = cart
    messages.success(request, f'{product.name} added to cart.')
    return redirect('home')


def remove_from_cart(request, product_id):
    cart = request.session.get('cart', {})
    product_id_str = str(product_id)

    if product_id_str in cart:
        del cart[product_id_str]

    request.session['cart'] = cart
    messages.success(request, 'Item removed from cart.')
    return redirect('cart')


def get_cart_data(request):
    cart = request.session.get('cart', {})
    cart_items = []
    subtotal = Decimal('0.00')
    gst_total = Decimal('0.00')
    grand_total = Decimal('0.00')

    for product_id, quantity in cart.items():
        product = get_object_or_404(Product, id=int(product_id))
        quantity = int(quantity)

        item_subtotal = product.price * quantity
        item_gst = (item_subtotal * product.gst_percent) / Decimal('100.00')
        item_total = item_subtotal + item_gst

        subtotal += item_subtotal
        gst_total += item_gst
        grand_total += item_total

        cart_items.append({
            'product': product,
            'quantity': quantity,
            'item_subtotal': item_subtotal,
            'item_gst': item_gst,
            'item_total': item_total,
        })

    return cart_items, subtotal, gst_total, grand_total


def cart_view(request):
    cart_items, subtotal, gst_total, grand_total = get_cart_data(request)

    return render(request, 'store/cart.html', {
        'cart_items': cart_items,
        'subtotal': subtotal,
        'gst_total': gst_total,
        'grand_total': grand_total,
    })


@login_required
def checkout_view(request):
    cart_items, subtotal, gst_total, grand_total = get_cart_data(request)

    if not cart_items:
        messages.error(request, 'Your cart is empty.')
        return redirect('home')

    if request.method == 'POST':
        full_name = request.POST.get('full_name')
        email = request.POST.get('email')
        phone = request.POST.get('phone')
        address = request.POST.get('address')
        city = request.POST.get('city')
        pincode = request.POST.get('pincode')

        client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
        razorpay_order = client.order.create({
            'amount': int(grand_total * 100),
            'currency': 'INR',
            'payment_capture': '1'
        })

        order = Order.objects.create(
            user=request.user,
            full_name=full_name,
            email=email,
            phone=phone,
            address=address,
            city=city,
            pincode=pincode,
            subtotal=subtotal,
            gst_total=gst_total,
            grand_total=grand_total,
            razorpay_order_id=razorpay_order['id'],
            payment_status='Pending'
        )

        for item in cart_items:
            OrderItem.objects.create(
                order=order,
                product=item['product'],
                product_name=item['product'].name,
                price=item['product'].price,
                gst_percent=item['product'].gst_percent,
                quantity=item['quantity'],
                line_total=item['item_total']
            )
            item['product'].stock -= item['quantity']
            item['product'].save()

        return render(request, 'store/checkout.html', {
            'cart_items': cart_items,
            'subtotal': subtotal,
            'gst_total': gst_total,
            'grand_total': grand_total,
            'order': order,
            'razorpay_order_id': razorpay_order['id'],
            'razorpay_key_id': settings.RAZORPAY_KEY_ID,
            'amount_paise': int(grand_total * 100),
            'show_payment': True,
        })

    return render(request, 'store/checkout.html', {
        'cart_items': cart_items,
        'subtotal': subtotal,
        'gst_total': gst_total,
        'grand_total': grand_total,
        'show_payment': False,
    })


@login_required
def payment_success(request):
    if request.method == 'POST':
        razorpay_order_id = request.POST.get('razorpay_order_id')
        razorpay_payment_id = request.POST.get('razorpay_payment_id')
        razorpay_signature = request.POST.get('razorpay_signature')
        order_id = request.POST.get('order_db_id')

        order = get_object_or_404(Order, id=order_id, user=request.user)

        client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))

        try:
            client.utility.verify_payment_signature({
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'razorpay_signature': razorpay_signature
            })

            order.payment_status = 'Paid'
            order.razorpay_payment_id = razorpay_payment_id
            order.save()

            request.session['cart'] = {}

            messages.success(request, 'Payment successful.')
            return render(request, 'store/order_success.html', {'order': order})

        except Exception:
            order.payment_status = 'Failed'
            order.save()
            messages.error(request, 'Payment verification failed.')
            return redirect('cart')

    return redirect('home')


@login_required
def my_orders(request):
    orders = Order.objects.filter(user=request.user).order_by('-created_at')
    return render(request, 'store/my_orders.html', {'orders': orders})


@login_required
def download_invoice(request, order_id):
    order = get_object_or_404(Order, id=order_id, user=request.user, payment_status='Paid')

    buffer = BytesIO()
    p = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    y = height - 50

    p.setFont("Helvetica-Bold", 16)
    p.drawString(50, y, "GST TAX INVOICE")

    y -= 30
    p.setFont("Helvetica", 11)
    p.drawString(50, y, f"Invoice No: INV-{order.id}")
    y -= 20
    p.drawString(50, y, f"Order ID: {order.id}")
    y -= 20
    p.drawString(50, y, f"Date: {order.created_at.strftime('%d-%m-%Y %H:%M')}")
    y -= 30

    p.setFont("Helvetica-Bold", 12)
    p.drawString(50, y, "Customer Details")
    y -= 20
    p.setFont("Helvetica", 11)
    p.drawString(50, y, f"Name: {order.full_name}")
    y -= 20
    p.drawString(50, y, f"Email: {order.email}")
    y -= 20
    p.drawString(50, y, f"Phone: {order.phone}")
    y -= 20
    p.drawString(50, y, f"Address: {order.address}, {order.city} - {order.pincode}")
    y -= 35

    p.setFont("Helvetica-Bold", 12)
    p.drawString(50, y, "Items")
    y -= 20

    p.setFont("Helvetica-Bold", 10)
    p.drawString(50, y, "Product")
    p.drawString(220, y, "Price")
    p.drawString(300, y, "Qty")
    p.drawString(360, y, "GST %")
    p.drawString(430, y, "Total")
    y -= 15

    p.line(50, y, 540, y)
    y -= 20

    p.setFont("Helvetica", 10)
    for item in order.items.all():
        p.drawString(50, y, item.product_name[:25])
        p.drawString(220, y, f"{item.price}")
        p.drawString(300, y, str(item.quantity))
        p.drawString(360, y, f"{item.gst_percent}")
        p.drawString(430, y, f"{item.line_total}")
        y -= 20

        if y < 100:
            p.showPage()
            y = height - 50

    y -= 10
    p.line(300, y, 540, y)
    y -= 20

    p.setFont("Helvetica-Bold", 11)
    p.drawString(320, y, f"Subtotal: Rs. {order.subtotal}")
    y -= 20
    p.drawString(320, y, f"GST Total: Rs. {order.gst_total}")
    y -= 20
    p.drawString(320, y, f"Grand Total: Rs. {order.grand_total}")

    y -= 40
    p.setFont("Helvetica", 10)
    p.drawString(50, y, "Seller: My E-Commerce Store")
    y -= 20
    p.drawString(50, y, "GSTIN: 29ABCDE1234F1Z5")
    y -= 20
    p.drawString(50, y, "This is a computer-generated invoice.")

    p.showPage()
    p.save()

    pdf = buffer.getvalue()
    buffer.close()

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="invoice_order_{order.id}.pdf"'
    response.write(pdf)
    return response

def search_view(request):
    query = request.GET.get('q', '')
    categories = Category.objects.all()
    products = Product.objects.filter(
        Q(name__icontains=query) | Q(description__icontains=query)
    ) if query else Product.objects.all()

    return render(request, 'store/home.html', {
        'categories': categories,
        'products': products,
        'query': query
    })


@login_required
def add_to_wishlist(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    Wishlist.objects.get_or_create(user=request.user, product=product)
    messages.success(request, f'{product.name} added to wishlist.')
    return redirect('home')


@login_required
def remove_from_wishlist(request, product_id):
    product = get_object_or_404(Product, id=product_id)

    Wishlist.objects.filter(user=request.user, product=product).delete()

    messages.success(request, f'{product.name} removed from wishlist.')

    return redirect(request.META.get('HTTP_REFERER', 'home'))


@login_required
def wishlist_view(request):
    wishlist_items = Wishlist.objects.filter(user=request.user).select_related('product')
    return render(request, 'store/wishlist.html', {'wishlist_items': wishlist_items})

def product_detail(request, slug):
    product = get_object_or_404(Product, slug=slug)
    return render(request, 'store/product_detail.html', {'product': product})


def update_cart(request, product_id, action):

    cart = request.session.get('cart', {})
    pid = str(product_id)

    if pid in cart:

        if action == "increase":
            cart[pid] += 1

        elif action == "decrease":

            cart[pid] -= 1

            if cart[pid] <= 0:
                del cart[pid]

    request.session['cart'] = cart

    return redirect('cart')