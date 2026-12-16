from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.db import transaction as db_transaction
from django.db.models import Q, Max
from django.contrib import messages
from decimal import Decimal
from django.http import JsonResponse
import random

from .models import User, Product, Transaction, MagicId, AppSettings
from .forms import TopUpForm, SendMoneyForm, BuyByIdForm, CreateUserForm, CreateProductForm, EditPriceForm, CreateMagicIdForm, PinForm

ALLOWED_OVERDRAFT = Decimal('-25.00')

def pin_required(request, user, manual=True):
    app_settings = AppSettings.objects.first()
    if not app_settings or not app_settings.pin_enabled:
        return False
    
    if not app_settings.pin_enforced and not user.pin_set:
        return False

    if app_settings.pin_only_manual and not manual:
        return False

    return True

def index(request):
    app_settings = AppSettings.objects.first()
    q = request.GET.get('q', '').strip()
    users = User.objects.annotate(last_tx=Max('transactions__timestamp')).order_by('-last_tx')
    if request.method == 'POST':
        q = request.POST.get('q', '').strip()
        if q:
            try:
                magic = MagicId.objects.get(id12=q)
                return redirect(magic.target)
            except MagicId.DoesNotExist:
                pass

            try:
                user = User.objects.get(id12=q)
                request.session.pop('pin_ok', None)
                return redirect(f"{reverse('user_detail', args=[user.id12])}")
            except User.DoesNotExist:
                messages.error(request, 'Kein User mit dieser ID gefunden.')
    return render(request, 'shop/index.html', {'users': users, 'q': q, 'app_settings': app_settings})

def user_detail(request, id12=None, username=None):
    if username:
        user = get_object_or_404(User, username=username)
        id12 = user.id12
        manual = True
    else:
        user = get_object_or_404(User, id12=id12)
        manual = False
    app_settings = AppSettings.objects.first()

    pin_verified = True
    if pin_required(request, user, manual):
        pin_verified = False
    if request.method == 'POST' and request.POST.get('action') == 'check_pin':
        form = PinForm(request.POST)
        if form.is_valid() and form.cleaned_data['pin'] == user.pin:
            pin_verified = True
        else:
            messages.error(request, 'Falsche PIN')
    else:
        form = PinForm()

    if not pin_verified:
        return render(request, 'shop/pin_required.html', {
            'user': user,
            'form': form
        })

    topup_form = TopUpForm()
    send_form = SendMoneyForm()
    buyid_form = BuyByIdForm()
    products = Product.objects.filter(visible=True)

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'topup':
            form = TopUpForm(request.POST)
            if form.is_valid():
                amount = form.cleaned_data['amount']
                with db_transaction.atomic():
                    user.balance += amount
                    user.save()
                    Transaction.objects.create(tx_type='TOPUP', amount=amount, user=user, note='Aufladung')
                messages.success(request, f'{amount}€ aufgeladen.')
            else:
                messages.error(request, 'Ungültiger Betrag.')
            return redirect('user_detail', id12=id12)

        elif action == 'topup_quick':
            try:
                amount = Decimal(request.POST.get('amount'))
            except Exception:
                messages.error(request, 'Ungültiger Betrag.')
                return redirect('user_detail', id12=id12)
            with db_transaction.atomic():
                user.balance += amount
                user.save()
                Transaction.objects.create(tx_type='TOPUP', amount=amount, user=user, note='Schnell-Aufladung')
            messages.success(request, f'{amount}€ aufgeladen.')
            return redirect('user_detail', id12=id12)

        elif action == 'buy':
            pid = request.POST.get('product_id')
            try:
                product = Product.objects.get(id12=pid)
            except Product.DoesNotExist:
                messages.error(request, 'Produkt nicht gefunden.')
                return redirect('user_detail', id12=id12)

            if user.balance - product.price < ALLOWED_OVERDRAFT:
                messages.error(request, 'Kauf würde Überziehungslimit überschreiten.')
                return redirect('user_detail', id12=id12)
            with db_transaction.atomic():
                user.balance -= product.price
                user.save()
                Transaction.objects.create(tx_type='BUY', amount=product.price, user=user, product=product)
            messages.success(request, f'Produkt {product.name} gekauft.')
            return redirect(f"{reverse('user_detail', args=[id12])}?bought=1")

        elif action == 'buy_by_id':
            form = BuyByIdForm(request.POST)
            if form.is_valid():
                pid = form.cleaned_data['product_id']
                try:
                    product = Product.objects.get(id12=pid)
                except Product.DoesNotExist:
                    messages.error(request, 'Produkt nicht gefunden.')
                    return redirect('user_detail', id12=id12)
                if user.balance - product.price < ALLOWED_OVERDRAFT:
                    messages.error(request, 'Kauf würde Überziehungslimit überschreiten.')
                    return redirect('user_detail', id12=id12)
                with db_transaction.atomic():
                    user.balance -= product.price
                    user.save()
                    Transaction.objects.create(tx_type='BUY', amount=product.price, user=user, product=product)
                messages.success(request, f'Produkt {product.name} gekauft.')
                return redirect(f"{reverse('user_detail', args=[id12])}?bought=1")
            else:
                messages.error(request, 'Ungültige Produkt-ID.')
            return redirect('user_detail', id12=id12)

        elif action == 'send':
            form = SendMoneyForm(request.POST)
            if form.is_valid():
                to_user = form.cleaned_data['to_user']
                amount = form.cleaned_data['amount']
                if user.balance - amount < ALLOWED_OVERDRAFT:
                    messages.error(request, 'Überziehungslimit würde überschritten.')
                    return redirect('user_detail', id12=id12)
                with db_transaction.atomic():
                    user.balance -= amount
                    to_user.balance += amount
                    user.save(); to_user.save()
                    Transaction.objects.create(tx_type='SEND', amount=amount, user=user, to_user=to_user)
                messages.success(request, f'{amount}€ an {to_user.display_name} gesendet.')
            else:
                messages.error(request, 'Ungültige Eingabe.')
            return redirect('user_detail', id12=id12)

        elif action == 'withdraw':
            try:
                amount = Decimal(request.POST.get('amount'))
            except Exception:
                messages.error(request, 'Ungültiger Betrag.')
                return redirect('user_detail', id12=id12)
            if user.balance - amount < ALLOWED_OVERDRAFT:
                messages.error(request, 'Überziehungslimit würde überschritten.')
                return redirect('user_detail', id12=id12)
            with db_transaction.atomic():
                user.balance -= amount
                user.save()
                Transaction.objects.create(tx_type='WITHDRAW', amount=amount, user=user)
            messages.success(request, f'{amount}€ entnommen.')
            return redirect('user_detail', id12=id12)

        elif action == 'undo_last':
            last = user.transactions.last()
            if not last:
                messages.error(request, 'Keine Transaktion zum Rückgängig machen.')
                return redirect('user_detail', id12=id12)
            with db_transaction.atomic():
                if last.tx_type == 'BUY':
                    user.balance += last.amount
                    user.save()
                elif last.tx_type == 'TOPUP':
                    user.balance -= last.amount
                    user.save()
                elif last.tx_type == 'SEND':
                    to_user = last.to_user
                    if to_user:
                        to_user.balance -= last.amount
                        to_user.save()
                    user.balance += last.amount
                    user.save()
                elif last.tx_type == 'WITHDRAW':
                    user.balance += last.amount
                    user.save()
                last.canceled = True
                last.save()
                messages.success(request, 'Letzte Transaktion rückgängig gemacht.')
            return redirect('user_detail', id12=id12)

        elif action == 'undo_specific':
            tx_id = request.POST.get('transaction_id')
            try:
                tx = Transaction.objects.get(pk=tx_id, user=user)
            except Transaction.DoesNotExist:
                messages.error(request, 'Transaktion nicht gefunden.')
                return redirect('user_detail', id12=id12)
            undo_transaction(tx, request)
            return redirect('user_detail', id12=id12)

        elif action == 'redo_specific':
            tx_id = request.POST.get('transaction_id')
            try:
                tx = Transaction.objects.get(pk=tx_id, user=user)
            except Transaction.DoesNotExist:
                messages.error(request, 'Transaktion nicht gefunden.')
                return redirect('user_detail', id12=id12)
            redo_transaction(tx, request)
            return redirect('user_detail', id12=id12)
        
        elif action == 'change_pin':
            form = PinForm(request.POST)
            if form.is_valid():
                user.pin = form.cleaned_data['pin']
                user.pin_set = True
                user.save()
                messages.success(request, 'PIN geändert.')
            else:
                messages.error(request, 'Ungültige PIN.')
            return redirect('user_detail', id12=id12)


    last_transactions = Transaction.objects.filter(Q(user=user) | Q(to_user=user)).order_by('-timestamp')[:10]
    context = {
        'user': user,
        'products': products,
        'last_transactions': last_transactions,
        'topup_form': topup_form,
        'send_form': send_form,
        'buyid_form': buyid_form,
        'app_settings': app_settings,
    }
    return render(request, 'shop/user_detail.html', context)

def undo_transaction(tx, request):
    user = tx.user
    with db_transaction.atomic():
        if tx.tx_type == 'BUY':
            user.balance += tx.amount
            user.save()
        elif tx.tx_type == 'TOPUP':
            user.balance -= tx.amount
            user.save()
        elif tx.tx_type == 'SEND':
            to_user = tx.to_user
            if to_user:
                to_user.balance -= tx.amount
                to_user.save()
            user.balance += tx.amount
            user.save()
        elif tx.tx_type == 'WITHDRAW':
            user.balance += tx.amount
            user.save()
        tx.canceled = True
        tx.save()
        messages.success(request, 'Transaktion rückgängig gemacht.')

def redo_transaction(tx, request):
    user = tx.user
    with db_transaction.atomic():
        if tx.tx_type == 'BUY':
            user.balance -= tx.amount
            user.save()
        elif tx.tx_type == 'TOPUP':
            user.balance += tx.amount
            user.save()
        elif tx.tx_type == 'SEND':
            to_user = tx.to_user
            if to_user:
                to_user.balance += tx.amount
                to_user.save()
            user.balance -= tx.amount
            user.save()
        elif tx.tx_type == 'WITHDRAW':
            user.balance -= tx.amount
            user.save()
        tx.canceled = False
        tx.save()
        messages.success(request, 'Transaktion wiederhergestellt.')

def manage(request):
    app_settings = AppSettings.objects.first()
    magic_ids = MagicId.objects.all().order_by('id12')
    users = User.objects.all().order_by('username')
    products = Product.objects.all().order_by('name')

    if request.method == 'POST':
        if 'create_user' in request.POST:
            form = CreateUserForm(request.POST)
            if form.is_valid():
                form.save()
                messages.success(request, 'User erstellt.')
                return redirect('manage')
            else:
                messages.error(request, 'Fehler beim Erstellen des Users.')

        elif 'create_product' in request.POST:
            form = CreateProductForm(request.POST, request.FILES)
            if form.is_valid():
                form.save()
                messages.success(request, 'Produkt erstellt.')
                return redirect('manage')
            else:
                messages.error(request, 'Fehler beim Erstellen des Produkts.')

        elif 'edit_price' in request.POST:
            pid = request.POST.get('product_pk')
            product = get_object_or_404(Product, pk=pid)
            form = EditPriceForm(request.POST, instance=product)
            if form.is_valid():
                form.save()
                messages.success(request, 'Preis geändert.')
                return redirect('manage')
            else:
                messages.error(request, 'Fehler beim Aktualisieren des Preises.')
        elif 'toggle_visibility' in request.POST:
            pid = request.POST.get('product_pk')
            product = get_object_or_404(Product, pk=pid)

            product.visible = not product.visible
            product.save()

            state = "sichtbar" if product.visible else "ausgeblendet"
            messages.success(request, f'Produkt wurde {state}.')

            return redirect('manage')    

        elif 'create_magic_id' in request.POST:
            form = CreateMagicIdForm(request.POST)
            if form.is_valid():
                form.save()
                messages.success(request, 'Magic ID erstellt.')
                return redirect('manage')
            else:
                messages.error(request, 'Fehler beim Erstellen der Magic ID.')

        elif 'delete_magic_id' in request.POST:
            mid = request.POST.get('magic_id_pk')
            magicid = get_object_or_404(MagicId, pk=mid)
            # Delete the MagicId instead of editing it
            magicid.delete()
            messages.success(request, 'Magic ID gelöscht.')
            return redirect('manage')

        elif 'update_app_settings' in request.POST:
            show_menu = request.POST.get('show_manage_menu') == 'on'
            show_balance = request.POST.get('show_balance_in_user_list') == 'on'
            pin_enabled = request.POST.get('pin_enabled') == 'on'
            pin_enforced = request.POST.get('pin_enforced') == 'on'
            pin_only_manual = request.POST.get('pin_only_manual') == 'on'

            if not app_settings:
                app_settings = AppSettings.objects.create(
                    show_manage_menu=show_menu,
                    show_balance_in_user_list=show_balance,
                    pin_enabled=pin_enabled,
                    pin_enforced=pin_enforced,
                    pin_only_manual=pin_only_manual
                )
            else:
                app_settings.show_manage_menu = show_menu
                app_settings.show_balance_in_user_list = show_balance
                app_settings.pin_enabled = pin_enabled
                app_settings.pin_enforced = pin_enforced
                app_settings.pin_only_manual = pin_only_manual
                app_settings.save()

            messages.success(request, 'PIN-Einstellungen gespeichert.')
            return redirect('manage')


    create_user_form = CreateUserForm()
    create_product_form = CreateProductForm()
    edit_price_form = EditPriceForm()
    create_magicid_form = CreateMagicIdForm()
    return render(request, 'shop/manage.html', {
        'users': users,
        'products': products,
        'create_user_form': create_user_form,
        'create_product_form': create_product_form,
        'edit_price_form': edit_price_form,
        'magic_ids': magic_ids,
        'create_magicid_form': create_magicid_form,
        'app_settings': app_settings,
    })
def generate_unique_id(request):
    while True:
        new_id = str(random.randint(10**11, 10**12 - 1))  # 12-stellig
        if not User.objects.filter(id12=new_id).exists() and not Product.objects.filter(id12=new_id).exists():
            return JsonResponse({"id": new_id})