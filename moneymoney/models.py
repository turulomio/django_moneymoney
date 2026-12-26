from datetime import date, timedelta
from decimal import Decimal
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Case, When, Sum, Subquery, F, Window, Min, Max, DateField, OuterRef, ExpressionWrapper, DurationField, FloatField
from django.core.cache import cache
from django.db.models.functions import FirstValue, LastValue, ExtractMonth, ExtractYear, Cast, Extract
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils import timezone
from moneymoney import ios, functions
from moneymoney.types import eConcept, eProductType, eOperationType
from pydicts import lod_ymv, casts
from pydicts.currency import Currency



RANGE_RECOMENDATION_CHOICES =( 
    (1, "All"), 
    (2, "SMA 10, 50, 200"), 
    (3, "SMA 100"), 
    (4, "Strict SMA 10, 50, 200"), 
    (5, "Strict SMA 100"), 
    (6, "Strict SMA 10, 100"), 
    (7, "None"), 
    (8, "SMA 10"), 
    (9, "SMA 5"), 
    (10, "HMA 10"), 
)

class CurrencyPair:
    def __init__(self, from_, to_):
        self.from_=from_
        self.to_=to_

        self.SUPPORTED=[
            ("EUR", "USD", 74747),
            ("XAU", "EUR", 81747),
            ("XAU", "USD", 81757),
        ]

        self.direct_supported=False
        self.reverse_supported=False
        self.supported=False
        self.associated_id=None # Products Id asociado al par
        for pair in self.SUPPORTED:
            if pair[0]==self.from_ and pair[1]==self.to_:
                self.direct_supported=True
                self.reverse_supported=False
                self.supported=True
                self.associated_id=pair[2]
            elif pair[1]==self.from_ and pair[0]==self.to_:
                self.direct_supported=False
                self.reverse_supported=True
                self.supported=True
                self.associated_id=pair[2]

    def get_factor(self, datetime_,  request=None):
        return self.get_dictionary(datetime_, request)["quote"]
        
        
    def get_dictionary(self, datetime_, request=None):
        """
            Gets the factor to pass a currency to other in a datetime
            Params:
                - get_quotes_result: Dictionary result of Quotes.get_quote. Poner None para que se calcule3
            Returns and object or None

            Si no lo encuentra deveulve 1


        """      
        if self.from_==self.to_:
            return {"datetime": datetime_, "quote": 1, "quotes_id": None}
        
        q=Quotes.get_quote(self.associated_id, datetime_, request)
        if q is None or q.quote==0:
            return {"datetime": datetime_, "quote": 1, "quotes_id": None}

        if self.direct_supported==True:
            return {"datetime": datetime_, "quote": q.quote, "quotes_id": q.id}
        elif self.reverse_supported==True:
            return {"datetime": datetime_, "quote": 1/q.quote, "quotes_id": None}
        else:
            return {"datetime": datetime_, "quote": 1, "quotes_id": None}

    



class Accounts(models.Model):
    name = models.TextField(blank=True, null=True)
    banks = models.ForeignKey('Banks',  models.DO_NOTHING, related_name="accounts", blank=False, null=False)
    active = models.BooleanField(blank=False, null=False)
    number = models.CharField(max_length=24, blank=True, null=True)
    currency = models.TextField(blank=False,  null=False, choices=settings.CURRENCIES_CHOICES)
    decimals=models.IntegerField(blank=False, null=False)

    class Meta:
        managed = True
        db_table = 'accounts'
        ordering = ['name']
        indexes = [
            models.Index(fields=['banks', 'active'], name='acc_bank_active_idx'),
            models.Index(fields=['active'], name='acc_active_idx'),
        ]
        
    def __str__(self):
        return self.fullName()
                
    @staticmethod
    def post_payload(name="New account", banks="http://testserver/api/banks/3/", active=True, number="01234567890123456789", currency="EUR", decimals=2):
        return {
            "name": name, 
            "banks":banks, 
            "active":active, 
            "number":number, 
            "currency":currency, 
            "decimals": decimals, 
        }

    @staticmethod
    def hurl(request, id):
        return request.build_absolute_uri(reverse('accounts-detail', args=(id, )))
        
    def fullName(self):
        return "{} ({})".format(_(self.name), _(self.banks.name))
        
    def is_deletable(self):
        """Función que devuelve un booleano si una cuenta es borrable, es decir, que no tenga registros dependientes."""
        if self.id==4:#Cash
            return False
            
        if (
                Accountsoperations.objects.filter(accounts_id=self.id).exists() or
                Creditcards.objects.filter(accounts_id=self.id).exists() or
                Investments.objects.filter(accounts_id=self.id).exists()
            ):
            return False
        return True

    ## @return Tuple (balance_account_currency | balance_user_currency)
    def balance(self, dt, currency_user):
        r={}
        b=Accountsoperations.objects.filter(accounts=self, datetime__lte=dt).select_related("accounts").aggregate(Sum("amount"))["amount__sum"]
        if b is None:
            r["balance_account_currency"]=Decimal('0')
        else:
            r["balance_account_currency"]=b
        pair=CurrencyPair(self.currency,currency_user)
        r["balance_user_currency"]=r["balance_account_currency"]*pair.get_factor(dt)
        return r

    @staticmethod
    def accounts_balance(qs, dt, currency_user, request=None):
        """
            qs. Queryset Accounts
            balance_account_currency can be calculated if all accounts in qs has the same currency
        """
        currencies_in_qs=Accounts.currencies(qs)
        r={}
        if len(currencies_in_qs)==1: #One currency only
            b=Accountsoperations.objects.filter(accounts__in=qs, datetime__lte=dt).select_related("accounts").aggregate(Sum("amount"))["amount__sum"]
            if b is None:
                r["balance_account_currency"]=Decimal('0')
            else:
                r["balance_account_currency"]=b
            pair=CurrencyPair(currencies_in_qs[0], currency_user)
            r["balance_user_currency"]=r["balance_account_currency"]*pair.get_factor(dt, request)
        else:
            r["balance_account_currency"]=None
            r["balance_user_currency"]=Decimal("0")
            for currency in currencies_in_qs:
                b = Accountsoperations.objects.filter(accounts__in=qs, datetime__lte=dt, accounts__currency=currency).select_related("accounts").aggregate(Sum("amount"))["amount__sum"] or Decimal('0')
                pair=CurrencyPair(currency, currency_user)
                r["balance_user_currency"]=r["balance_user_currency"]+b*pair.get_factor(dt, request)
        return r

                
            
    @staticmethod
    def currencies(qs=None):
        """
        Returns a list with distinct currencies in accounts
        """
        if qs  is None:
            return list(Accounts.objects.order_by().values_list("currency",flat=True).distinct())
        else:
            return list(qs.order_by().values_list("currency",flat=True).distinct())
        
    def amount_string(self, value):
        """
            Returns a string rounded to the number of decimals of this account

            Args:
                value (number): Any number

            Returns:
                str
        """
        return Currency(value, self.currency).string(self.decimals)

class Operationstypes(models.Model):
    name = models.TextField()

    class Meta:
        managed = True
        db_table = 'operationstypes'
        
    def __str__(self):
        return self.fullName()
        
    def fullName(self):
        return _(self.name)

## This model is not in Xulpymoney to avoid changing a lot of code
class Stockmarkets(models.Model):
    name = models.TextField(blank=False, null=False)
    country=models.CharField(max_length=5, blank=False, null=False)
    starts=models.TimeField(blank=False, null=False)
    closes=models.TimeField(blank=False, null=False)
    starts_futures=models.TimeField(blank=False, null=False)
    closes_futures=models.TimeField(blank=False, null=False)
    zone=models.TextField(blank=False, null=False)

    class Meta:
        managed = True
        db_table = 'stockmarkets'

    def __str__(self):
        return self.fullName()
        
    def fullName(self):
        return _(self.name)
        
    ## Returns the close time of a given date
    def dtaware_closes(self, date):

        return casts.dtaware(date, self.closes, self.zone)
    
    def dtaware_closes_futures(self, date):
        return casts.dtaware(date, self.closes_futures, self.zone)

    def dtaware_today_closes_futures(self):
        return self.dtaware_closes_futures(date.today())
    
    ## Returns a datetime with timezone with the todays stockmarket closes
    def dtaware_today_closes(self):
        return self.dtaware_closes(date.today())

    ## Returns the starttime of a given date
    def dtaware_starts(self, date):
        return casts.dtaware(date, self.starts, self.zone)
    ## Returns a datetime with timezone with the todays stockmarket closes
    def dtaware_today_starts(self):
        return casts.dtaware(date.today(), self.starts, self.zone)


    ## When we don't know the datetime of a quote because the webpage we are scrapping doesn't gives us, we can use this functions
    ## - If it's saturday or sunday it returns last friday at close time
    ## - If it's not weekend and it's after close time it returns todays close time
    ## - If it's not weekend and it's before open time it returns yesterday close time. If it's monday it returns last friday at close time
    ## - If it's not weekend and it's after opent time and before close time it returns aware current datetime
    ## @param delay Boolean that if it's True (default) now  datetime is minus 15 minutes. If False uses now datetime
    ## @return Datetime aware, always. It can't be None
    def estimated_datetime_for_intraday_quote(self, delay=True):
        if delay==True:
            now=casts.dtaware_now(self.zone)-timedelta(minutes=15)
        else:
            now=casts.dtaware_now(self.zone)
        if now.weekday()<5:#Weekday
            if now>self.dtaware_today_closes():
                return self.dtaware_today_closes()
            elif now<self.dtaware_today_starts():
                if now.weekday()>0:#Tuesday to Friday
                    return casts.dtaware(date.today()-timedelta(days=1), self.closes, self.zone)
                else: #Monday
                    return casts.dtaware(date.today()-timedelta(days=3), self.closes, self.zone)
            else:
                return now
        elif now.weekday()==5:#Saturday
            return casts.dtaware(date.today()-timedelta(days=1), self.closes, self.zone)
        elif now.weekday()==6:#Sunday
            return casts.dtaware(date.today()-timedelta(days=2), self.closes, self.zone)

    ## When we don't know the date pf a quote of a one quote by day product. For example funds... we'll use this function
    ## - If it's saturday or sunday it returns last thursday at close time
    ## - If it's not weekend and returns yesterday close time except if it's monday that returns last friday at close time
    ## @return Datetime aware, always. It can't be None
    def estimated_datetime_for_daily_quote(self):
        now=casts.dtaware_now(self.zone)
        if now.weekday()<5:#Weekday
            if now.weekday()>0:#Tuesday to Friday
                return casts.dtaware(date.today()-timedelta(days=1), self.closes, self.zone)
            else: #Monday
                return casts.dtaware(date.today()-timedelta(days=3), self.closes, self.zone)
        elif now.weekday()==5:#Saturday
            return casts.dtaware(date.today()-timedelta(days=2), self.closes, self.zone)
        elif now.weekday()==6:#Sunday
            return casts.dtaware(date.today()-timedelta(days=3), self.closes, self.zone)


class Accountsoperations(models.Model):
    concepts = models.ForeignKey('Concepts', models.DO_NOTHING)
    amount = models.DecimalField(max_digits=100, decimal_places=2)
    comment = models.TextField(blank=True, null=True)
    accounts = models.ForeignKey(Accounts, models.DO_NOTHING)
    datetime = models.DateTimeField(blank=False, null=False)
    associated_transfer=models.ForeignKey("Accountstransfers", models.DO_NOTHING, blank=True, null=True)
    associated_cc=models.ForeignKey("Creditcards", models.DO_NOTHING, blank=True, null=True)
    refund_original = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="refunds")    

    class Meta:
        managed = True
        db_table = 'accountsoperations'
        indexes = [
            models.Index(fields=['accounts', 'datetime'], name='accops_acc_dt_idx'),
            models.Index(fields=['datetime'], name='accops_dt_idx'),
        ]
        
    def __str__(self):
        return functions.string_oneline_object(self)
        
    def __repr__(self):
        return functions.string_oneline_object(self)
        


    @staticmethod
    def post_payload(accounts="http://testserver/api/accounts/4/",  concepts="http://testserver/api/concepts/1/", amount=1000,  comment="Opening account", datetime=None):
        if datetime is None:
            dt=timezone.now()
        else:
            dt=datetime
        return {
            "concepts":concepts, 
            "amount": amount, 
            "comment": comment, 
            "accounts": accounts, 
            "datetime": dt, 
        }

    def is_editable(self):
        if self.concepts is None:
            return False
        if self.concepts.id in (eConcept.BuyShares, eConcept.SellShares, 
            eConcept.Dividends, eConcept.CreditCardBilling, eConcept.AssistancePremium,
            eConcept.DividendsSaleRights, eConcept.BondsCouponRunPayment, eConcept.BondsCouponRunIncome, 
            eConcept.BondsCoupon, eConcept.RolloverPaid, eConcept.RolloverReceived):
            return False
        if self.associated_transfer is not None:
            return False
        return True

        
    def nice_comment(self):
        if self.associated_transfer is not None:
            if self.concepts.id==eConcept.TransferOrigin:
                return _("Transfer to {0}. {1}").format(self.associated_transfer.destiny.fullName(), self.comment)
            if self.concepts.id==eConcept.TransferDestiny:
                return _("Transfer from {0}. {1}").format(self.associated_transfer.origin.fullName(), self.comment)
            if self.concepts.id==eConcept.BankCommissions:
                return _("Transfer of {0} from {1} to {2}. {3}").format( 
                    self.associated_transfer.origin.amount_string(self.associated_transfer.amount),
                    self.associated_transfer.origin.fullName(), 
                    self.associated_transfer.destiny.fullName(), 
                    self.comment)
        
        elif self.concepts.id==eConcept.CreditCardRefund and self.refund_original is not None: #Old refunds can exist
            return _("Refund of operation at {0} with {1}. {2}").format( 
                    self.refund_original.datetime,
                    self.refund_original.amount,  
                    self.comment)
        
        elif self.concepts.id==eConcept.CreditCardBilling:
            qs=self.paid_accountsoperations.all().select_related("creditcards")
            if len(qs)>0:
                cc_name=qs[0].creditcards.name
            else:
                cc_name=""
            return  _("Billing {} movements of {}").format(len(qs), cc_name)
            
        elif hasattr(self, "dividends"):
            return _( "From {}. Gross {}. Net {}. Commission {}").format(
                self.dividends.investments.name, 
                self.dividends.investments.accounts.amount_string(self.dividends.gross), 
                self.dividends.investments.accounts.amount_string(self.dividends.net),
                self.dividends.investments.accounts.amount_string(self.dividends.commission)
            )
        
        elif hasattr(self,  "investmentsoperations"):
            return _("{}: {} shares. Amount: {}. Comission: {}. Taxes: {}").format(
                self.investmentsoperations.investments.name, 
                self.investmentsoperations.investments.shares_string(self.investmentsoperations.shares),
                self.investmentsoperations.investments.accounts.amount_string(self.investmentsoperations.shares*self.investmentsoperations.price),  
                self.investmentsoperations.investments.accounts.amount_string(self.investmentsoperations.commission), 
                self.investmentsoperations.investments.accounts.amount_string(self.investmentsoperations.taxes)
            )

        return self.comment
    
    def get_total_refunded_amount(self):
        """Calculates the total amount refunded against this transaction."""
        # Use a database aggregation (Sum) on the reverse relationship for efficiency
        total_refunded = self.refunds.aggregate(total=Sum('amount'))['total']
        return total_refunded or Decimal(0)

    @transaction.atomic
    def create_refund(self, datetime, refund_amount, comment):
        """Creates a refund transaction linked to this original sale."""
        refund_tx = Accountsoperations.objects.create(
            datetime=datetime,
            accounts=self.accounts, # Use the pre-fetched account object
            concepts=Concepts.objects.select_related("operationstypes").get(id=eConcept.CreditCardRefund), # query to optimize databases queries
            amount=refund_amount,
            refund_original=self, # 'self' is the pre-fetched original operation
            comment=comment,
        )

        # After creating, fetch the instance again with related objects
        # to avoid N+1 queries in the serializer.
        return Accountsoperations.objects.select_related(
            'accounts', 
            'concepts__operationstypes',
            'refund_original__accounts', 
            'refund_original__concepts__operationstypes',
            "dividends",
            "investmentsoperations"
        ).get(pk=refund_tx.pk)
    

    def creditcard_payment_undo(self):
        
        if self.concepts_id!=eConcept.CreditCardBilling:
            raise ValidationError(_("This account operation is not a credit card billing, so it can't be undone."))
        
        Creditcardsoperations.objects.filter(accountsoperations_id=self.id).update(paid_datetime=None,  paid=False, accountsoperations_id=None)
        self.delete() #Must be at the end due to middle queries


    def clean(self):            
        if self.concepts.operationstypes.id== eOperationType.Income and self.amount<0:
            raise ValidationError(_("Income operations amount must be greater or equal to 0."))
        if self.concepts.operationstypes.id == eOperationType.Expense and self.amount>0:
            raise ValidationError(_("Expense operations amount must be less or equal to 0."))
        # Refund
        if self.refund_original is not None:
            if self.refund_original.concepts.operationstypes.id != eOperationType.Expense:
                raise ValidationError("Only 'Expense' accounts operations can be refunded.")
                
            # Check if the refund amount exceeds the remaining refundable amount
            remaining_refundable = self.refund_original.amount + self.refund_original.get_total_refunded_amount()
            if self.amount > abs(remaining_refundable):
                raise ValidationError(f"Refund amount {Currency(self.amount, self.accounts.currency)} exceeds remaining refundable amount {Currency(remaining_refundable, self.accounts.currency)}")


    @transaction.atomic
    def save(self, *args, **kwargs):
        """
            This save must use self.fullClean when used as a model
        """
        self.full_clean()
        super(Accountsoperations, self).save(*args, **kwargs) #To generate io and then plio


class Banks(models.Model):
    name = models.TextField()
    active = models.BooleanField(default=True)

    class Meta:
        managed = True
        db_table = 'banks'
        indexes = [
            models.Index(fields=['active'], name='banks_active_idx'),
        ]      

    def __str__(self):
        return self.name  
        
    @staticmethod
    def post_payload(name="Bank for testing", active=True):
        return {
            "name": name, 
            "active": active, 
        }

    def balance_accounts(self):
        if hasattr(self, "_balance_accounts") is False:
            qs=Accounts.objects.all().filter(banks_id=self.id, active=True)
            self._balance_accounts=Accounts.accounts_balance(qs,  timezone.now(), 'EUR')["balance_user_currency"]
        return self._balance_accounts

    def balance_investments(self, request):
        if hasattr(self, "_balance_investments") is False:
            plio=ios.IOS.from_qs_investments(timezone.now(), request.user.profile.currency, self.investments(active=True), 3, request=request)
            self._balance_investments=plio.sum_total_io_current()["balance_user"]
        return self._balance_investments
        
    def balance_total(self, request):
        return self.balance_accounts()+self.balance_investments(request)

    def investments(self, active):
        investments= Investments.objects.all().select_related("products","products__productstypes","accounts").filter(accounts__banks__id=self.id, active=active)
        return investments

    def is_deletable(self):
        if self.id==3:#Personal management
            return False
            
        if Accounts.objects.filter(banks_id=self.id).exists() :
            return False
        return True

class Concepts(models.Model):
    name = models.TextField(blank=True, null=True)
    operationstypes = models.ForeignKey('Operationstypes', models.DO_NOTHING, blank=True, null=True)
    editable = models.BooleanField()

    class Meta:
        managed = True
        db_table = 'concepts'
        ordering = ['name']
        
    def __str__(self):
        return self.fullName()
        
    def fullName(self):
        return "{} - {}".format(_(self.name), _(self.operationstypes.name))
        
    @staticmethod
    def hurl(request, id):
        return request.build_absolute_uri(reverse('concepts-detail', args=(id, )))
    
    def get_used(self):
        return   Creditcardsoperations.objects.filter(concepts__id=self.id).count() + Accountsoperations.objects.filter(concepts__id=self.id).count() + Dividends.objects.filter(concepts__id=self.id).count()   

    def is_migrable(self):
        r=False
        # With data and includes expenses and incomes
        if self.operationstypes.id in [1,2] and self.id not in [1, 6, 37, 38,39,59,62,63,65,66, 67, 72, 75, 76, 77]:
           r= True
        return r

    @staticmethod
    def dictionary():
        dict_concepts={}
        for c in Concepts.objects.all():
            dict_concepts[c.id]=c
        return dict_concepts
        
    @staticmethod
    def post_payload(name="New concept", operationstypes="http://testserver/api/operationstypes/1/", editable=True):
        return {
            "name": name, 
            "operationstypes": operationstypes, 
            "editable": editable
        }

class Creditcards(models.Model):
    name = models.TextField()
    accounts = models.ForeignKey(Accounts, models.DO_NOTHING)
    deferred = models.BooleanField()
    maximumbalance = models.DecimalField(max_digits=100, decimal_places=2, blank=True, null=True)
    active = models.BooleanField()
    number = models.TextField(blank=True, null=True)

    class Meta:
        managed = True
        db_table = 'creditcards'

    def is_deletable(self):
        """Función que devuelve un booleano si una cuenta es borrable, es decir, que no tenga registros dependientes."""           
        if self.deferred==False:
            return True
        
        if Creditcardsoperations.objects.filter(creditcards_id=self.id).exists():
            return False
        return True
        
    @staticmethod
    def post_payload(name="New credit card", accounts="http://testserver/api/accounts/4/", deferred=True, maximumbalance=1000, active=True, number="12341234123412341243"):
        return {
            "name": name, 
            "accounts": accounts, 
            "deferred": deferred, 
            "maximumbalance": maximumbalance, 
            "active": active, 
            "number": number, 
        }

    def clean(self):
        if self.pk:  # Si la instancia ya existe (es una actualización)
            original_instance = Creditcards.objects.get(pk=self.pk)
            if original_instance.deferred != self.deferred:
                raise ValidationError({'deferred': _('This field cannot be updated after creation.')})

    @transaction.atomic
    def save(self, *args, **kwargs):
        self.full_clean()        
        super(Creditcards, self).save(*args, **kwargs) #To generate io and then plio

    @transaction.atomic
    def pay(self,cco_ids, dt_payment ):
        """
            Makes a payment 
        """
        if not self.deferred:
            raise ValidationError(_("You can't make a payment if the credit card is not deferred."))


        qs_cco=Creditcardsoperations.objects.all().filter(pk__in=(cco_ids))
        sumamount=0
        for o in qs_cco:
            sumamount=sumamount+o.amount
        
        c=Accountsoperations()
        c.datetime=dt_payment
        c.concepts_id=eConcept.CreditCardBilling
        c.amount=sumamount
        c.accounts=self.accounts
        c.comment=""
        c.save()

        #Modifica el registro y lo pone como paid y la datetime de pago y añade la opercuenta
        for o in qs_cco:
            o.paid_datetime=dt_payment
            o.paid=True
            o.accountsoperations_id=c.id
            o.save()

        return c

class Creditcardsoperations(models.Model):
    concepts = models.ForeignKey(Concepts, models.DO_NOTHING)
    amount = models.DecimalField(max_digits=100, decimal_places=2)
    comment = models.TextField(blank=True, null=True)
    creditcards = models.ForeignKey(Creditcards, models.DO_NOTHING)
    paid = models.BooleanField()
    paid_datetime = models.DateTimeField(blank=True, null=True)
    accountsoperations= models.ForeignKey(Accountsoperations, models.DO_NOTHING, null=True, blank=True,  related_name="paid_accountsoperations")
    datetime = models.DateTimeField(blank=True, null=True)

    class Meta:
        managed = True
        db_table = 'creditcardsoperations'
        indexes = [
            models.Index(fields=['creditcards', 'paid'], name='ccops_card_paid_idx'),
        ]
        
    @staticmethod
    def post_payload(
        creditcards="http://testserver/api/creditcards/1/",  
        concepts="http://testserver/api/concepts/1/", 
        amount=1000,  
        comment="CCO Comment", 
        datetime=timezone.now(), 
        paid=False, 
        paid_datetime=None,
    ):
        return {
            "concepts":concepts, 
            "amount": amount, 
            "comment": comment, 
            "creditcards": creditcards, 
            "datetime": datetime, 
            "paid": paid, 
            "paid_datetime": paid_datetime, 
        }

    def clean(self):
        if not self.creditcards.deferred:
            raise ValidationError(_("You can't create a credit card operation if the credit card is not deferred. Just create a normal account operation."))
        
        # Validation: accountsoperations must be null if not paid, and not null if paid
        if not self.paid and self.accountsoperations is not None:
            raise ValidationError({'accountsoperations': _("An accounts operation cannot be associated with an unpaid credit card operation.")})
        if self.paid and self.accountsoperations is None:
            raise ValidationError({'accountsoperations': _("A paid credit card operation must have an associated accounts operation.")})
        
    @transaction.atomic
    def save(self, *args, **kwargs):
        self.full_clean()        
        super(Creditcardsoperations, self).save(*args, **kwargs) #To generate io and then plio




class Dividends(models.Model):
    investments = models.ForeignKey('Investments', models.DO_NOTHING)
    gross = models.DecimalField(max_digits=100, decimal_places=2)
    taxes = models.DecimalField(max_digits=100, decimal_places=2)
    net = models.DecimalField(max_digits=100, decimal_places=2, blank=True, null=True)
    dps = models.DecimalField(max_digits=100, decimal_places=6, blank=True, null=True)
    datetime = models.DateTimeField(blank=True, null=True)
    accountsoperations = models.OneToOneField("Accountsoperations", models.DO_NOTHING, null=True, blank=True)
    commission = models.DecimalField(max_digits=100, decimal_places=2, blank=True, null=True)
    concepts = models.ForeignKey(Concepts, models.DO_NOTHING)
    currency_conversion = models.DecimalField(max_digits=10, decimal_places=6)

    class Meta:
        managed = True
        db_table = 'dividends'
        indexes = [
            models.Index(fields=['investments', 'datetime'], name='div_inv_dt_idx'),
        ]


    @staticmethod
    def post_payload( investments="http://testserver/api/investments/1/", 
                                    gross=1000, 
                                    taxes=210, 
                                    net=790, 
                                    dps=0.1, 
                                    datetime=None, 
                                    accountsoperations=None, 
                                    commission=10, 
                                    concepts="http://testserver/api/concepts/39/", 
                                    currency_conversion=1
    ):
        if datetime is None:
            datetime=timezone.now()
        return {
            "investments": investments,
            "gross": gross, 
            "taxes": taxes, 
            "net":net, 
            "dps": dps, 
            "datetime":datetime, 
            "accountsoperations": accountsoperations, 
            "commission": commission, 
            "concepts": concepts, 
            "currency_conversion":currency_conversion, 
        }

    @staticmethod
    def hurl(request, id):
        return request.build_absolute_uri(reverse('dividends-detail', args=(id, )))
        
    @transaction.atomic
    def delete(self):
        self.accountsoperations.delete()
        super().delete()

    @staticmethod
    def lod_ym_netgains_dividends(request,  dt_from=None,  dt_to=None, ids=None):
        """
            Returns a list of rows with a structure as in lod_ymv.lod_ymv_transposition
            if dt_from and dt_to is not None only shows this range dividends, else all database registers
            if ids is None returns all investments dividends, else return some investments ids List of ids
        """
            
        ld=[]
        for currency in Accounts.currencies():
            d=Dividends.objects.filter(investments__accounts__currency=currency)
            if ids is not None:
                d=d.filter(investments__id__in=ids)
            if dt_from is not None:
                d=d.filter(datetime__gte=dt_from)
            if dt_to is not None:
                d=d.filter(datetime__lte=dt_to)
            
            d=d.values("datetime__year","datetime__month").annotate(sum=Sum("net"))
            for o in  d:
                ld.append({"year":o["datetime__year"], "month":o["datetime__month"], "value": Assets.money_convert(casts.dtaware_month_end(o["datetime__year"], o["datetime__month"], request.user.profile.zone), o["sum"], currency, request.user.profile.currency)})
        return lod_ymv.lod_ymv_transposition(ld)


    def clean(self):
        if self.commission < 0 or self.taxes < 0:
            raise ValidationError(_("Taxes and commissions must be equal or greater than zero"))
        
    @transaction.atomic
    def save(self, *args, **kwargs):
        if self.accountsoperations is None:#Insert
            self.accountsoperations=Accountsoperations()
        self.accountsoperations.datetime=self.datetime
        self.accountsoperations.concepts=self.concepts
        self.accountsoperations.amount=self.net-self.commission
        self.accountsoperations.comment=""
        self.accountsoperations.accounts=self.investments.accounts
        self.accountsoperations.save()

        self.full_clean()        
        super(Dividends, self).save(*args, **kwargs) #To generate io and then plio


class Investments(models.Model):
    name = models.TextField()
    active = models.BooleanField()
    accounts = models.ForeignKey(Accounts, models.DO_NOTHING)
    selling_price = models.DecimalField(max_digits=100, decimal_places=6)
    products = models.ForeignKey('Products', models.DO_NOTHING, blank=False, null=False)
    selling_expiration = models.DateField(blank=True, null=True)
    daily_adjustment = models.BooleanField()
    balance_percentage = models.DecimalField(max_digits=18, decimal_places=6)
    decimals=models.IntegerField(blank=False, null=False, default=6) #Refers to shares decimals

    class Meta:
        managed = True
        db_table = 'investments'
        ordering = ['name']
        indexes = [
            models.Index(fields=['active', 'accounts'], name='inv_active_acc_idx'),
            models.Index(fields=['products'], name='inv_products_idx'),
        ]
        

    def __str__(self):
        return self.fullName()

    def quote_string(self, value):
        """
            Returns a string with Currency.string ouput with self.products.decimals. 
        """
        return Currency(value, self.products.currency).string(self.products.decimals)
    
    def shares_string(self,value):
        """ 
            Returns a string with the number of shares round to investments.decimals

            Args:
                value (number): Any number
        """
        return str(round(value,self.decimals))


    def fullName(self):
        return "{} ({})".format(self.name, self.accounts.name)
    
    @staticmethod
    def hurl(request, id):
        return request.build_absolute_uri(reverse('investments-detail', args=(id, )))


    @staticmethod
    def post_payload(name="Investment for testing", active="True", accounts="http://testserver/api/accounts/4/", selling_price=0, products="http://testserver/api/products/79329/", selling_expiration=None, daily_adjustment=False, balance_percentage=100, decimals=6):
        return {
            "name": name,
            "active": active, 
            "accounts": accounts, 
            "selling_price":selling_price, 
            "products": products, 
            "selling_expiration":selling_expiration, 
            "daily_adjustment": daily_adjustment, 
            "balance_percentage": balance_percentage, 
            "decimals": decimals, 
        }

    def hasSameAccountCurrency(self):
        """
            Returns a boolean
            Check if investment currency is the same that account currency
        """
        if self.products.currency==self.accounts.currency:
            return True
        return False
        
        
    def selling_expiration_alert(self):
        if self.selling_price is None:
            return False
        if self.selling_price==Decimal(0):
            return False
        if self.selling_expiration is None:
            return False
        if self.selling_expiration<date.today():
            return True
        return False


    def queryset_for_investments_products_combos_order_by_fullname():
        ids=[]
        for investment in sorted(Investments.objects.select_related('accounts').select_related('products').filter(products__obsolete=False), key=lambda o: (o.fullName(), o.accounts.name)):
            ids.append(investment.id)
        preserved = Case(*[When(pk=pk, then=pos) for pos, pk in enumerate(ids)])
        queryset = Investments.objects.select_related('accounts').filter(pk__in=ids).order_by(preserved)
        return queryset
        
    def shares_from_db_investmentsoperations(self):        
        r=Investmentsoperations.objects.filter(investments=self).aggregate(Sum("shares"))["shares__sum"]
        if r is None:
            r=Decimal(0)
        return r

    def set_attributes_after_investmentsoperations_crud(self):      
        if self.active is False:
            self.active=True
        # Changes selling expiration after investmentsoperations CRUD y 0 shares
        if self.selling_expiration is not None and self.selling_expiration>=date.today() and self.shares_from_db_investmentsoperations()==0:
            self.selling_expiration=date.today()-timedelta(days=1)
        self.save()
        

    @staticmethod
    def currencies():
        """
        Returns a list with distinct currencies in accounts
        """
        return list(Investments.objects.order_by().values_list("products__currency",flat=True).distinct())
        
class Investmentsoperations(models.Model):
    operationstypes = models.ForeignKey(Operationstypes, models.DO_NOTHING, blank=False, null=False)
    investments = models.ForeignKey(Investments, models.DO_NOTHING, blank=False, null=False)
    shares = models.DecimalField(max_digits=100, decimal_places=6, blank=False, null=False)
    taxes = models.DecimalField(max_digits=100, decimal_places=2, blank=False, null=False)
    commission = models.DecimalField(max_digits=100, decimal_places=2, blank=False, null=False)
    price = models.DecimalField(max_digits=100, decimal_places=6, blank=False, null=False)
    datetime = models.DateTimeField(blank=False, null=False)
    comment = models.TextField(blank=True, null=True)
    currency_conversion = models.DecimalField(max_digits=30, decimal_places=10, blank=False, null=False)
    associated_ao=models.OneToOneField("Accountsoperations", models.DO_NOTHING, blank=True, null=True)
    associated_it=models.ForeignKey("Investmentstransfers", models.DO_NOTHING, blank=True, null=True)


    class Meta:
        managed = True
        db_table = 'investmentsoperations'
        indexes = [
            models.Index(fields=['investments', 'datetime'], name='invops_inv_dt_idx'),
            models.Index(fields=['datetime'], name='invops_dt_idx'),
        ]
        
    def __str__(self):
        return functions.string_oneline_object(self)

    @staticmethod
    def hurl(request, id):
        return request.build_absolute_uri(reverse('investmentsoperations-detail', args=(id, )))


    def nice_comment(self):
        if self.associated_it is not None:
            return _("{0} transfer from '{1}' to '{2}' started at {3}. {4}").format(
                self.investments.products.productstypes.fullName(),#Same for both investments in investments transfer
                self.associated_it.investments_origin.fullName(),
                self.associated_it.investments_destiny.fullName(),
                self.associated_it.datetime_origin,
                "" if self.comment is None else self.comment)

    @staticmethod
    def post_payload(investments="http://testserver/api/investments/1/", datetime=timezone.now(), shares=1000, price=10,  taxes=0, commission=0,  operationstypes="http://testserver/api/operationstypes/4/", currency_conversion=1):
        return {
            "operationstypes": operationstypes, 
            "investments": investments, 
            "shares": shares, 
            "taxes":taxes, 
            "commission": commission, 
            "price": price, 
            "datetime": datetime, 
            "comment": "", 
            "currency_conversion": currency_conversion, 
        }

    def clean(self):
        # Checks investment has quotes
        if not Quotes.objects.filter(products=self.investments.products).exists():
            raise ValidationError(_("Investment operation can't be created because its related product hasn't quotes."))

        if self.datetime and self.datetime > timezone.now():
            raise ValidationError(_("Investment operations cannot have a datetime in the future."))

    @transaction.atomic
    def delete(self):
        investment=self.investments
        if self.associated_ao is not None:
            self.associated_ao.delete()
        super().delete()
        investment.set_attributes_after_investmentsoperations_crud()

    @transaction.atomic
    def save(self, *args, **kwargs):
        """
        Saves the investment operation and generates or updates its associated
        account operation (Accountsoperations) by evaluating portfolio metrics through IOS.
        """
        self.full_clean()
        super(Investmentsoperations, self).save(*args, **kwargs) #To generate io and then plio

        # Set its investment to active.
        self.investments.set_attributes_after_investmentsoperations_crud()

        if self.associated_ao and self.associated_ao.id is not None:
            self.associated_ao.delete()
            self.associated_ao = None
        
        # No associated ao if daily_adjustment
        if self.investments.daily_adjustment is True: #Because it uses adjustment information
            return
        
        # Updates associated ao
        plio = ios.IOS.from_ids(timezone.now(), "EUR", [self.investments.id, ], 1, request=None) # I set EUR to reuse this code but __user values will not be used
        # Searches io investments operations of the comment
        io = None
        for o in plio.d_io(self.investments.id):
            if o["id"] == self.id:
                io = o
        
        if io is None:
            raise ValidationError(_(f"Could not calculate portfolio metrics for investment operation {self.id}."))

        if self.operationstypes.id==eOperationType.SharesPurchase:#Compra Acciones
            c=Accountsoperations()
            c.datetime=self.datetime
            c.concepts_id=eConcept.BuyShares
            c.amount=round(-io['net_account'],2) # Accountsoperations model
            c.comment=self.comment
            c.accounts=self.investments.accounts
            c.save()
            self.associated_ao=c
        elif self.operationstypes.id==eOperationType.SharesSale:#// Venta Acciones
            c=Accountsoperations()
            c.datetime=self.datetime
            c.concepts=Concepts.objects.get(pk=eConcept.SellShares)
            c.amount=round(io['net_account'],2)# Accountsoperations model
            c.comment=self.comment
            c.accounts=self.investments.accounts
            c.save()
            self.associated_ao=c
        elif self.operationstypes.id in [eOperationType.SharesAdd, eOperationType.TransferFunds]:
            if self.commission!=0:#No associated_ao
                c=Accountsoperations()
                c.datetime=self.datetime
                c.concepts=Concepts.objects.get(pk=eConcept.BankCommissions)
                c.amount=round(-io['taxes_account']-io['commission_account'],2)# Accountsoperations model
                c.comment=self.comment
                c.accounts=self.investments.accounts
                c.save()
                self.associated_ao=c
        super(Investmentsoperations, self).save(update_fields=['associated_ao']) #Forces and update to avoid double insert a integrity key error

class Investmentstransfers(models.Model):
    """
        If datetime_destiny is null, transfers hasn't finished
        investments_destiny is known
    """
    datetime_origin = models.DateTimeField(blank=False, null=False)
    investments_origin= models.ForeignKey('Investments', models.CASCADE, blank=False, null=False, related_name="origin")
    shares_origin=models.DecimalField(max_digits=100, decimal_places=6, blank=False, null=False) #Can be positive and negative
    price_origin=models.DecimalField(max_digits=100, decimal_places=6, blank=False, null=False, validators=[MinValueValidator(Decimal(0))])
    commission_origin=models.DecimalField(max_digits=100, decimal_places=2, blank=False, null=False, validators=[MinValueValidator(Decimal(0))], default=0)
    taxes_origin=models.DecimalField(max_digits=100, decimal_places=2, blank=False, null=False, validators=[MinValueValidator(Decimal(0))], default=0)
    currency_conversion_origin = models.DecimalField(max_digits=30, decimal_places=10, blank=False, null=False, validators=[MinValueValidator(Decimal(0))], default=1)

    datetime_destiny = models.DateTimeField(blank=True, null=True, default=None)
    investments_destiny= models.ForeignKey('Investments', models.CASCADE, blank=False, null=False, related_name="destiny")
    shares_destiny=models.DecimalField(max_digits=100, decimal_places=6, blank=True, null=True) #Can be positive and negative
    price_destiny=models.DecimalField(max_digits=100, decimal_places=6, blank=True, null=True, validators=[MinValueValidator(Decimal(0))])
    commission_destiny=models.DecimalField(max_digits=100, decimal_places=2, blank=True, null=True, validators=[MinValueValidator(Decimal(0))], default=0)
    taxes_destiny=models.DecimalField(max_digits=100, decimal_places=2, blank=True, null=True, validators=[MinValueValidator(Decimal(0))], default=0)
    currency_conversion_destiny  = models.DecimalField(max_digits=30, decimal_places=10, blank=True, null=True, validators=[MinValueValidator(Decimal(0))], default=1)

    comment=models.TextField(blank=True, null=False)


    @staticmethod
    def post_payload(
        datetime_origin=timezone.now(), 
        investments_origin="http://testserver/api/investments/1/", 
        shares_origin=-1000, 
        price_origin=10, 
        commission_origin=0, 
        taxes_origin=0, 
        currency_conversion_origin=1,   
        datetime_destiny=timezone.now(), 
        investments_destiny="http://testserver/api/investments/1/",         
        shares_destiny=1000, 
        price_destiny=10, 
        commission_destiny=0, 
        taxes_destiny=0, 
        currency_conversion_destiny=1,   
        comment=""
    ):
        return {
            "datetime_origin": datetime_origin,
            "investments_origin": investments_origin,
            "shares_origin": shares_origin,
            "price_origin": price_origin,  
            "commission_origin": commission_origin, 
            "taxes_origin": taxes_origin, 
            "currency_conversion_origin": currency_conversion_origin,   
            "datetime_destiny": datetime_destiny,
            "investments_destiny": investments_destiny,         
            "shares_destiny": shares_destiny, 
            "price_destiny": price_destiny, 
            "commission_destiny": commission_destiny, 
            "taxes_destiny": taxes_destiny, 
            "currency_conversion_destiny": currency_conversion_destiny,   
            "comment": comment, 
        }

    def clean(self):
        if self.finished() is True:
            if not self.investments_origin.products.productstypes==self.investments_destiny.products.productstypes:
                raise ValidationError(_("Investment transfer can't be created if products types are not the same"))
            
            if self.investments_origin.id==self.investments_destiny.id:
                raise ValidationError(_("Investment transfer can't be created if investments are the same"))
            
            if self.shares_origin is None or self.shares_destiny is None:
                raise ValidationError(_("Shares amount can't be null"))

            if self.shares_origin is not None and self.shares_destiny is not None and not functions.have_different_sign(self.shares_origin, self.shares_destiny):
                raise ValidationError(_("Shares amount can't be of the same sign"))



    class Meta:
        managed = True
        db_table = 'investmentstransfers'
        indexes = [
            models.Index(fields=['datetime_destiny'], name='invtrans_dt_dest_idx'),
        ]
        
    def __str__(self):
        return functions.string_oneline_object(self)
    

    def origin_investmentoperation(self):
        for io in self.investmentsoperations_set.all():
            if io.operationstypes_id == eOperationType.TransferSharesOrigin:
                return io
        return None
    
    def destiny_investmentoperation(self):
        for io in self.investmentsoperations_set.all():
            if io.operationstypes_id == eOperationType.TransferSharesDestiny:
                return io
        return None
        
    def finished(self):
        """
            Boolean to know if an IT is finished
        """
        return False if self.datetime_destiny is None else True
    
    @transaction.atomic
    def save(self, *args, **kwargs):
        ## Creates Investmentstransfer and generates id
        self.full_clean()
        super(Investmentstransfers, self).save(*args, **kwargs)
        
        ## Create or update origin
        origin_io=self.origin_investmentoperation()
        if origin_io is None:
            origin_io=Investmentsoperations()
        origin_io.datetime=self.datetime_origin
        origin_io.operationstypes_id=eOperationType.TransferSharesOrigin
        origin_io.investments=self.investments_origin
        origin_io.shares=self.shares_origin
        origin_io.price=self.price_origin
        origin_io.commission=self.commission_origin
        origin_io.taxes=self.taxes_origin
        origin_io.currency_conversion=self.currency_conversion_origin
        origin_io.associated_it=self
        origin_io.save()

        destiny_io=self.destiny_investmentoperation()
        if self.datetime_destiny is None: #IT unfinished. destiny_io must be deleted
            if destiny_io is not None:
                destiny_io.delete()
        else:
            ## Create or update destiny
            if destiny_io is None:
                destiny_io=Investmentsoperations()
            destiny_io.datetime=self.datetime_destiny
            destiny_io.operationstypes_id=eOperationType.TransferSharesDestiny
            destiny_io.investments=self.investments_destiny
            destiny_io.shares=self.shares_destiny
            destiny_io.price=self.price_destiny
            destiny_io.commission=self.commission_destiny
            destiny_io.taxes=self.taxes_destiny
            destiny_io.currency_conversion=self.currency_conversion_destiny
            destiny_io.associated_it=self
            destiny_io.save()

    @transaction.atomic
    def delete(self):
        Investmentsoperations.objects.filter(associated_it=self).delete()
        super().delete()

    def origin_gross_amount(self):
        return Currency(self.price_origin*self.shares_origin*self.investments_origin.products.real_leveraged_multiplier(), self.investments_origin.products.currency)

    def destiny_gross_amount(self):
        return Currency(self.price_destiny*self.shares_destiny*self.investments_destiny.products.real_leveraged_multiplier(), self.investments_destiny.products.currency)




class Leverages(models.Model):
    name = models.TextField()
    multiplier = models.DecimalField(max_digits=100, decimal_places=2)

    class Meta:
        managed = True
        db_table = 'leverages'

    def __str__(self):
        return self.fullName()
        
    def fullName(self):
        return _(self.name)

class Orders(models.Model):
    date = models.DateField(blank=False, null=False)
    expiration = models.DateField(blank=True, null=True) #An order can be permanent in some brokers
    shares = models.DecimalField(max_digits=100, decimal_places=6, blank=True, null=True)
    price = models.DecimalField(max_digits=100, decimal_places=6, blank=True, null=True)
    investments = models.ForeignKey(Investments, models.DO_NOTHING)
    executed = models.DateTimeField(blank=True, null=True)

    class Meta:
        managed = True
        db_table = 'orders'
        indexes = [
            models.Index(fields=['executed', 'expiration'], name='orders_exec_exp_idx'),
            models.Index(fields=['investments', 'executed'], name='orders_inv_exec_idx'),
        ]
        
    def currency_amount(self):
        return Currency(self.price*self.shares*self.investments.products.real_leveraged_multiplier(), self.investments.products.currency)
        
    def needs_stop_loss_warning(self):
        if self.shares>0 and self.price>self.investments.products.price_last():
            return True
        elif  self.shares<0 and self.price<self.investments.products.price_last():
            return True
        return False

    @staticmethod
    def post_payload(date_=timezone.now().date(), expiration=None, shares=100,  price=10,  investments="http://testserver/api/investments/1/", executed=None):
        return {
            "date": date_,
            "expiration": expiration, 
            "shares": shares, 
            "price":price, 
            "investments": investments, 
            "executed":executed, 
        }

class ProductsStrategies(models.Model):
    name = models.CharField(max_length=10,  blank=False, null=False)

    class Meta:
        managed = True


class Products(models.Model):
    """
        En este modelo se integran SistemProducts y PersonalProducts, para no generar dos tablas
        Se van a respetar los 100.000.000 primeros ids para productos de sistema
        El resto serán para personal products
        La generación de ids de system products será manual asistida
        
        Antes los tenia los system products con id<0 pero fallan las fixtures al iniciar una base de datos desde zero
        
    """
    name = models.TextField(blank=True, null=True)
    isin = models.TextField(blank=True, null=True)
    currency = models.TextField(blank=False,  null=False, choices=settings.CURRENCIES_CHOICES)
    productstypes = models.ForeignKey('Productstypes', models.DO_NOTHING, blank=True, null=True)
    agrupations = models.TextField(blank=True, null=True)
    web = models.TextField(blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    phone = models.TextField(blank=True, null=True)
    mail = models.TextField(blank=True, null=True)
    percentage = models.IntegerField(blank=False, null=False)
    productsstrategies=models.ForeignKey('Productsstrategies', models.DO_NOTHING, blank=False, null=False)
    leverages = models.ForeignKey(Leverages, models.DO_NOTHING)
    stockmarkets = models.ForeignKey(Stockmarkets, models.DO_NOTHING)
    comment = models.TextField(blank=True, null=True)
    obsolete = models.BooleanField()
    ticker_google = models.TextField(blank=True, null=True) 
    ticker_yahoo = models.TextField(blank=True, null=True) 
    ticker_morningstar = models.TextField(blank=True, null=True) 
    ticker_quefondos = models.TextField(blank=True, null=True) 
    ticker_investingcom = models.TextField(blank=True, null=True) 
    decimals = models.IntegerField(blank=True, null=True) #Refers to quotes decimals

    class Meta:
        managed = True
        db_table = 'products'
        ordering = ['name']

    def __str__(self):
        return self.fullName()
                        
    @staticmethod
    def post_system_payload(
        name="New system product", 
        isin="ES000000000",  
        currency="EUR", 
        productstypes="http://testserver/api/productstypes/2/", 
        agrupations="", 
        web="www.gentoo.org", 
        address="My street", 
        phone="9898989898", 
        mail="mailme@mail.com",
        percentage=100, 
        productsstrategies="http://testserver/api/productsstrategies/1/", 
        leverages="http://testserver/api/leverages/2/", 
        stockmarkets="http://testserver/api/stockmarkets/2/", 
        comment="System product comment", 
        obsolete=False, 
        ticker_google="", 
        ticker_yahoo="", 
        ticker_morningstar="", 
        ticker_quefondos="", 
        ticker_investingcomn="", 
        decimals=2
        ):
        return {
            "name": name, 
            "isin":isin, 
            "currency":currency, 
            "productstypes":productstypes, 
            "agrupations":agrupations, 
            "web":web, 
            "address":address, 
            "phone":phone, 
            "mail":mail, 
            "percentage":percentage, 
            "productsstrategies":productsstrategies, 
            "leverages":leverages, 
            "stockmarkets":stockmarkets, 
            "comment":comment, 
            "obsolete":obsolete, 
            "ticker_google":ticker_google, 
            "ticker_yahoo":ticker_yahoo, 
            "ticker_morningstar":ticker_morningstar, 
            "ticker_quefondos":ticker_quefondos, 
            "ticker_investingcomn":ticker_investingcomn, 
            "decimals": decimals, 
            "system": True
        }    
        
    @staticmethod
    def post_personal_payload(
        name="New personal product", 
        isin="ES000000000",  
        currency="EUR", 
        productstypes="http://testserver/api/productstypes/2/", 
        agrupations="", 
        web="www.gentoo.org", 
        address="My street", 
        phone="9898989898", 
        mail="mailme@mail.com",
        percentage=100, 
        productsstrategies="http://testserver/api/productsstrategies/1/", 
        leverages="http://testserver/api/leverages/2/", 
        stockmarkets="http://testserver/api/stockmarkets/2/", 
        comment="Personal product comment", 
        obsolete=False, 
        ticker_google="", 
        ticker_yahoo="", 
        ticker_morningstar="", 
        ticker_quefondos="", 
        ticker_investingcomn="", 
        decimals=2, 
        ):
        return {
            "name": name, 
            "isin":isin, 
            "currency":currency, 
            "productstypes":productstypes, 
            "agrupations":agrupations, 
            "web":web, 
            "address":address, 
            "phone":phone, 
            "mail":mail, 
            "percentage":percentage, 
            "productsstrategies":productsstrategies, 
            "leverages":leverages, 
            "stockmarkets":stockmarkets, 
            "comment":comment, 
            "obsolete":obsolete, 
            "ticker_google":ticker_google, 
            "ticker_yahoo":ticker_yahoo, 
            "ticker_morningstar":ticker_morningstar, 
            "ticker_quefondos":ticker_quefondos, 
            "ticker_investingcomn":ticker_investingcomn, 
            "decimals": decimals, 
            "system": False # To diff from system
        }
        
    @staticmethod
    def hurl(request, id):
        return request.build_absolute_uri(reverse('products-detail', args=(id, )))
        
    @staticmethod
    def qs_distinct_with_investments(only_active=True):
        """
            Get queryset with all distinct products that have investments
            if only_active is True show only active investments
        """
        qs_investments=Investments.objects.all()
        if only_active is True:
            qs_investments=qs_investments.filter(active=True)
        # Query to get quotes with that datetimes
        return Products.objects.filter(investments__id__in=Subquery(qs_investments.values("id"))).distinct()

    def fullName(self):
        """
        Returns the full name of the product, combining its name and the stock market's name.
        """
        return "{} ({})".format(self.name, _(self.stockmarkets.name))
    
    def quote_last(self, request=None):
        """
        Retrieves the most recent quote for this product.

        Args:
            request (HttpRequest, optional): The current HTTP request object.
                                             If provided, it can be used for request-level caching.

        Returns:
            Quotes: The latest Quotes object for this product, or None if no quote is found.
        """
        req = getattr(request, '_request', request) if request else None
        dt = req.start if req is not None and hasattr(req, 'start') else timezone.now()
        return Quotes.get_quote(self.id, dt, req)
    
    def quote_penultimate(self, request=None):
        """
        Retrieves the second most recent (penultimate) quote for this product.

        Args:
            request (HttpRequest, optional): The current HTTP request object.
                                             If provided, it can be used for request-level caching.

        Returns:
            Quotes: The penultimate Quotes object for this product, or None if not found
                    or if there's no last quote to base the search on.
        """
        req = getattr(request, '_request', request) if request else None
        lastquote=self.quote_last(req)
        if lastquote is None:
            return None

        penultimatedt=casts.dtaware_day_end_from_date(lastquote.datetime.date()-timedelta(days=1), 'UTC')
        return Quotes.get_quote(self.id, penultimatedt, req)
    
    def quote_lastyear(self, request=None):
        """
        Retrieves the quote for this product from approximately one year ago
        (specifically, the last quote available at the end of the previous year
        relative to the latest quote's date).

        Args:
            request (HttpRequest, optional): The current HTTP request object.
                                             If provided, it can be used for request-level caching.

        Returns:
            Quotes: The last year's Quotes object for this product, or None if not found
                    or if there's no last quote to base the search on.
        """
        req = getattr(request, '_request', request) if request else None
        lastquote=self.quote_last(req)
        if lastquote is None:
            return None
        lastyeardt=casts.dtaware_year_end(lastquote.datetime.year-1, 'UTC')
        return Quotes.get_quote(self.id, lastyeardt, req)

    def price_last(self,request=None):
        """
        Returns the price (quote value) of the most recent quote for this product.

        Args:
            request (HttpRequest, optional): The current HTTP request object.
                                             If provided, it can be used for request-level caching.

        Returns:
            Decimal: The quote price, or Decimal('0') if no quote is found.
        """
        return self.quote_last(request).quote if self.quote_last(request) else 0

    def price_penultimate(self,request=None):
        """
        Returns the price (quote value) of the second most recent (penultimate) quote for this product.

        Args:
            request (HttpRequest, optional): The current HTTP request object.
                                             If provided, it can be used for request-level caching.

        Returns:
            Decimal: The quote price, or Decimal('0') if no penultimate quote is found.
        """
        return self.quote_penultimate(request).quote if self.quote_penultimate(request) else 0

    def price_lastyear(self,request=None):
        """
        Returns the price (quote value) of the last year's quote for this product.

        Args:
            request (HttpRequest, optional): The current HTTP request object.
                                             If provided, it can be used for request-level caching.

        Returns:
            Decimal: The quote price, or Decimal('0') if no last year's quote is found.
        """
        return self.quote_lastyear(request).quote if self.quote_lastyear(request) else 0

       
    ## IBEXA es x2 pero esta en el pricio
    ## CFD DAX no está en el precio
    def real_leveraged_multiplier(self):
        if self.productstypes.id in (eProductType.CFD, eProductType.Future):
            return self.leverages.multiplier
        return 1
        
    def ohclMonthlyBeforeSplits(self):
        if hasattr(self, "_ohcl_monthly_before_splits") is False:
        # This is the main query
            self._ohcl_monthly_before_splits = Quotes.objects.filter(
                products_id=self.id
            ).annotate(
                # 1. First, create the 'month' field that we will partition by.
                month=ExtractMonth('datetime'),
                year=ExtractYear('datetime')
            ).values(# This .values() call now defines our GROUP BY clause
                    'year', 'month').annotate(
                # 2. Next, apply all calculations as window functions.
                # This calculates the result for each row's respective month.
                # Note that Min() and Max() can also be used as window functions.
                open=Window(
                    expression=FirstValue('quote'),
                    partition_by=[F('year'),F('month')],
                    order_by=F('datetime').asc()
                ),
                high=Window(
                    expression=Max('quote'),
                    partition_by=[F('year'),F('month')]
                ),
                low=Window(
                    expression=Min('quote'),
                    partition_by=[F('year'),F('month')]
                ),
                close=Window(
                    expression=LastValue('quote'),
                    partition_by=[F('year'),F('month')],
                    order_by=F('datetime').asc()
                )
            ).values(
                # 3. Now, select only the columns we need.
                'year','month', 'open', 'high', 'low', 'close', 'products_id'
            ).distinct("year","month").order_by('year','month') # 4. Use distinct() to get one unique row per month.

        return list(self._ohcl_monthly_before_splits)

    def ohclDailyBeforeSplits(self):
        if hasattr(self, "_ohcl_daily_before_splits") is False:
            self._ohcl_daily_before_splits = Quotes.objects.filter(
                products_id=self.id
            ).annotate(
                # 1. First, create the 'month' field that we will partition by.
                date=Cast('datetime', output_field=DateField()),
            ).values('date').annotate(# This .values() call now defines our GROUP BY clause
                # 2. Next, apply all calculations as window functions.
                # This calculates the result for each row's respective month.
                # Note that Min() and Max() can also be used as window functions.
                open=Window(
                    expression=FirstValue('quote'),
                    partition_by=[F('date')],
                    order_by=F('datetime').asc()
                ),
                high=Window(
                    expression=Max('quote'),
                    partition_by=[F('date')]
                ),
                low=Window(
                    expression=Min('quote'),
                    partition_by=[F('date')]
                ),
                close=Window(
                    expression=FirstValue('quote'),
                    partition_by=[F('date')],
                    order_by=F('datetime').desc()
                )
            ).values(
                # 3. Now, select only the columns we need.
                'date', 'open', 'high', 'low', 'close', 'products_id'
            ).distinct("date").order_by('date') # 4. Use distinct() to get one unique row per month.
        return list(self._ohcl_daily_before_splits)
        
    def compare_with(self, other_product):
        """
            Compare product quotes between this product and other
            Returns a list of dictionaries ordered by datetime
        """
        from .models import Quotes
        # from django.db.models import (
        #     Subquery, OuterRef, F, FloatField, DurationField,
        #     BigIntegerField, ExpressionWrapper
        # )
        # from django.db.models.functions import Cast,Extract

        # 1. Define your two base querysets
        qs_better = Quotes.objects.filter(products=self).order_by('datetime')
        qs_worse = Quotes.objects.filter(products=other_product)

        # 2. Create two subqueries: one for the value, one for the datetime.
        # A subquery can only return a single column, so we need two.

        # Subquery to find the latest value
        subquery_value = qs_worse.filter(
            datetime__lte=OuterRef('datetime')
        ).order_by('-datetime').values('quote')[:1]

        # Subquery to find the datetime of that latest value
        subquery_datetime = qs_worse.filter(
            datetime__lte=OuterRef('datetime')
        ).order_by('-datetime').values('datetime')[:1]

        # 3. Annotate the first queryset with all calculated fields
        comparison_queryset = qs_better.annotate(
            # Get the corresponding value and datetime from the other stock
            price_better=F('quote'),
            price_worse=Subquery(subquery_value),
            datetime_worse=Subquery(subquery_datetime),
        ).annotate(
            # Calculate the time difference. The result is a DurationField
            diff=Extract(
                     ExpressionWrapper(F('datetime') - F('datetime_worse'), output_field=DurationField()
            ), "epoch"), 
            price_ratio=Cast(F('quote'), FloatField()) / Cast(F('price_worse'), FloatField())
        ).values("datetime", "price_better", "price_worse", "diff", "price_ratio").order_by("datetime")
        return list(comparison_queryset)



    @staticmethod
    def next_system_products_id():
        return Products.objects.filter(id__lt=10000000).order_by("-id")[0].id+1

class Quotes(models.Model):
    datetime = models.DateTimeField(blank=False, null=False)
    quote = models.DecimalField(max_digits=18, decimal_places=6, blank=False, null=False)
    products = models.ForeignKey(Products, models.DO_NOTHING, blank=False, null=False)

    class Meta:
        managed = True
        db_table = 'quotes'
        indexes = [
            models.Index(fields=['products', 'datetime'], name='quotes_prod_dt_idx'),
            models.Index(fields=['datetime'], name='quotes_dt_idx'),
        ]
        
    def __str__(self):
        return f"Quote ({self.id}) of '{self.products.name}' at {self.datetime} is {self.quote}"

        
    @staticmethod
    def qs_last_quotes():
        """
            Returns a Quotes queryset with the last quotes of all products with quotes
        """
        return Quotes.objects.order_by(
                'products_id', 
                '-datetime'
            ).distinct(
                'products_id'
            )     

    @staticmethod
    def post_payload(products="http://testserver/api/products/79329/", datetime=None, quote=10):
        if datetime is None:
            datetime = timezone.now()
        return {
            "datetime": datetime, 
            "products": products, 
            "quote": quote, 
        }


    @transaction.atomic
    def save(self, *args, **kwargs):
        if self.datetime-timezone.now()>timedelta(days=1):
            return _("Error saving '{0}'. Datetime it's in the future").format(self)
        quotes=Quotes.objects.filter(datetime=self.datetime, products=self.products).select_related("products")
        if quotes.exists():
            quotes.update(quote=self.quote)
            return _("Updating '{0}'").format(quotes)
        else:
            models.Model.save(self)
            return _("Inserting '{0}'").format(self)

    @staticmethod
    def hurl(request, id): ##Do not use url, conflicts with self.url in drf
        return request.build_absolute_uri(reverse('quotes-detail', args=(id, )))
    
    @staticmethod
    def get_quote(product_id, datetime_, request=None):
        """
            Gets a quote object of a product in a datetime or less.
            Returns and object or None

            Si no lo encuentra deveulve un precio de 0


            Las consultas a quotes son masivas por eso, voy a crear en el middleware un cache en cada request
            Si el parametro request es pasado se usará si no no

            Tendrá llaves (product_id, datetime )

            El asked datetime es el pasado por parametro y el datetime final es el quote.datetime
        """

        req = getattr(request, '_request', request) if request else None

        if req is not None and hasattr(req, 'cache_quotes'):
            if (product_id, datetime_) in req.cache_quotes:
                req.quotes_hit_count += 1
                req.quotes_request_count += 1
                return req.cache_quotes[(product_id, datetime_)]
            req.quotes_request_count += 1

        is_old = datetime_ < timezone.now() - timedelta(days=1)
        cache_key = f"quote_{product_id}_{datetime_.timestamp()}" if is_old else None

        if is_old:
            cached_val = cache.get(cache_key, "NOT_FOUND")
            if cached_val != "NOT_FOUND":
                if req is not None and hasattr(req, 'cache_quotes'):
                    req.cache_quotes[(product_id, datetime_)] = cached_val
                    if hasattr(req, 'quotes_server_cache_hit_count'):
                        req.quotes_server_cache_hit_count += 1
                return cached_val

        try:
            r=Quotes.objects.filter(products__id=product_id, datetime__lte=datetime_).select_related("products").order_by("-datetime")[0]
            if req is not None and hasattr(req, 'cache_quotes'):
                req.cache_quotes[(product_id, datetime_)] = r
            if is_old:
                cache.set(cache_key, r, timeout=60*60*24*30) # Se cachea 30 días
            return r
        except IndexError:
            if req is not None and hasattr(req, 'cache_quotes'):
                req.cache_quotes[(product_id, datetime_)] = None
            if is_old:
                cache.set(cache_key, None, timeout=60*60*24*30) # También cacheamos los None para evitar consultas repetidas
            return None

class Productspairs(models.Model):
    name = models.CharField(max_length=200, blank=False, null=False)
    a = models.ForeignKey(Products, on_delete=models.DO_NOTHING, related_name='products')
    b = models.ForeignKey(Products, on_delete=models.DO_NOTHING, related_name='+')

    class Meta:
        managed = True
        db_table = 'productspairs'

class Productstypes(models.Model):
    name = models.TextField()

    class Meta:
        managed = True
        db_table = 'productstypes'
        
    def __str__(self):
        return self.fullName()
        
    def fullName(self):
        return _(self.name)

class Splits(models.Model):
    datetime = models.DateTimeField()
    products = models.ForeignKey(Products, models.DO_NOTHING)
    before = models.IntegerField()
    after = models.IntegerField()
    comment = models.TextField(blank=True, null=True)

    class Meta:
        managed = True
        db_table = 'splits'

    def clean(self):
        super().clean()
        if self.before is not None and self.before <= 0:
            raise ValidationError({'before': _('Before must be greater than zero.')})
        if self.after is not None and self.after <= 0:
            raise ValidationError({'after': _('After must be greater than zero.')})

    def apply_adjustments(self):
        if self.before <= 0 or self.after <= 0:
            return
        
        factor = Decimal(self.after) / Decimal(self.before)

        # 1. Adjust Quotes before the split datetime
        Quotes.objects.filter(products=self.products, datetime__lt=self.datetime).update(
            quote=F('quote') / factor
        )

        # 2. Adjust Investmentsoperations before the split datetime
        Investmentsoperations.objects.filter(investments__products=self.products, datetime__lt=self.datetime).update(
            shares=F('shares') * factor,
            price=F('price') / factor
        )

        # 3. Adjust Investments selling_price
        Investments.objects.filter(products=self.products).update(
            selling_price=F('selling_price') / factor
        )

        # 4. Adjust Dividends.dps before the split datetime
        Dividends.objects.filter(investments__products=self.products, datetime__lt=self.datetime).update(
            dps=F('dps') / factor
        )

        # 5. Adjust Orders before the split datetime
        Orders.objects.filter(investments__products=self.products, date__lt=self.datetime.date()).update(
            shares=F('shares') * factor,
            price=F('price') / factor
        )

        # 6. Adjust Dps before the split datetime
        Dps.objects.filter(products=self.products, date__lt=self.datetime.date()).update(
            gross=F('gross') / factor
        )

        # 7. Adjust EstimationsDps before the split datetime
        EstimationsDps.objects.filter(products=self.products, date_estimation__lt=self.datetime.date()).update(
            estimation=F('estimation') / factor
        )

        # Refresh investments metadata
        for inv in Investments.objects.filter(products=self.products):
            inv.set_attributes_after_investmentsoperations_crud()

        # Clear Django cache
        cache.clear()

    def revert_adjustments(self):
        if self.before <= 0 or self.after <= 0:
            return

        factor = Decimal(self.after) / Decimal(self.before)

        # 1. Revert Quotes before the split datetime
        Quotes.objects.filter(products=self.products, datetime__lt=self.datetime).update(
            quote=F('quote') * factor
        )

        # 2. Revert Investmentsoperations before the split datetime
        Investmentsoperations.objects.filter(investments__products=self.products, datetime__lt=self.datetime).update(
            shares=F('shares') / factor,
            price=F('price') * factor
        )

        # 3. Revert Investments selling_price
        Investments.objects.filter(products=self.products).update(
            selling_price=F('selling_price') * factor
        )

        # 4. Revert Dividends.dps before the split datetime
        Dividends.objects.filter(investments__products=self.products, datetime__lt=self.datetime).update(
            dps=F('dps') * factor
        )

        # 5. Revert Orders before the split datetime
        Orders.objects.filter(investments__products=self.products, date__lt=self.datetime.date()).update(
            shares=F('shares') / factor,
            price=F('price') * factor
        )

        # 6. Revert Dps before the split datetime
        Dps.objects.filter(products=self.products, date__lt=self.datetime.date()).update(
            gross=F('gross') * factor
        )

        # 7. Revert EstimationsDps before the split datetime
        EstimationsDps.objects.filter(products=self.products, date_estimation__lt=self.datetime.date()).update(
            estimation=F('estimation') * factor
        )

        # Refresh investments metadata
        for inv in Investments.objects.filter(products=self.products):
            inv.set_attributes_after_investmentsoperations_crud()

        # Clear Django cache
        cache.clear()

    @transaction.atomic
    def save(self, *args, **kwargs):
        self.full_clean()
        
        if self.pk is not None:
            try:
                orig = Splits.objects.get(pk=self.pk)
                orig.revert_adjustments()
            except Splits.DoesNotExist:
                pass

        super().save(*args, **kwargs)
        self.apply_adjustments()

    @transaction.atomic
    def delete(self, *args, **kwargs):
        self.revert_adjustments()
        super().delete(*args, **kwargs)


class StrategiesTypes(models.IntegerChoices):
    PairsInSameAccount = 1, _('Pairs in same account')
    Ranges = 2,  _('Product ranges')
    Generic = 3, _('Generic') 
    FastOperations = 4, _('Fast operations') 



class StrategiesPairsInSameAccount(models.Model):
    strategy = models.OneToOneField("Strategies", on_delete=models.CASCADE, primary_key=True)
    worse_product = models.ForeignKey(Products, on_delete=models.DO_NOTHING, related_name='worse_product')
    better_product = models.ForeignKey(Products, on_delete=models.DO_NOTHING, related_name='better_product')
    account = models.ForeignKey(Accounts, on_delete=models.DO_NOTHING)

    class Meta:
        managed = True
        db_table = 'strategies_pairs_in_same_account'

    @staticmethod
    def post_payload(
        strategy, 
        worse_product="http://testserver/api/products/79329/", 
        better_product="http://testserver/api/products/79328/", 
        account="http://testserver/api/accounts/4/"
    ):
        return {
            "strategy": strategy,
            "worse_product": worse_product,
            "better_product": better_product,
            "account": account,
        }

class StrategiesProductsRange(models.Model):
    strategy = models.OneToOneField("Strategies", on_delete=models.CASCADE, primary_key=True)
    product = models.ForeignKey(Products, on_delete=models.DO_NOTHING)
    investments = models.ManyToManyField("Investments", blank=False)
    percentage_between_ranges = models.DecimalField(blank=False, null=False,max_digits=100, decimal_places=6)
    percentage_gains = models.DecimalField(blank=False, null=False, max_digits=100, decimal_places=6)
    amount = models.DecimalField(blank=False, null=False, max_digits=100, decimal_places=6)
    recomendation_method = models.IntegerField(choices=RANGE_RECOMENDATION_CHOICES)
    only_first = models.BooleanField(blank=False, null=False)

    class Meta:
        managed = True
        db_table = 'strategies_products_range'

    @staticmethod
    def post_payload(
        strategy, 
        investments,
        product="http://testserver/api/products/79329/",
        percentage_between_ranges=0.05,
        percentage_gains=0.10,
        amount=10000,
        recomendation_method=1,
        only_first=False
    ):
        return {
            "strategy": strategy,
            "product": product,
            "investments": investments,
            "percentage_between_ranges": percentage_between_ranges,
            "percentage_gains": percentage_gains,
            "amount": amount,
            "recomendation_method": recomendation_method,
            "only_first": only_first,
        }

class StrategiesGeneric(models.Model):
    strategy = models.OneToOneField("Strategies", on_delete=models.CASCADE, primary_key=True)
    investments = models.ManyToManyField("Investments", blank=False)

    class Meta:
        managed = True
        db_table = 'strategies_generic'

    @staticmethod
    def post_payload(
        strategy, 
        investments
    ):
        return {
            "strategy": strategy,
            "investments": investments,
        }

class StrategiesFastOperations(models.Model):
    strategy = models.OneToOneField("Strategies", on_delete=models.CASCADE, primary_key=True)
    accounts = models.ManyToManyField("accounts", blank=False)

    class Meta:
        managed = True
        db_table = 'strategies_fast_operations'

    @staticmethod
    def post_payload(
        strategy, 
        accounts
    ):
        """
        Static method 

        @param strategy Dictionary with strategy object
        @param accounts List of urls
        """
        return {
            "strategy": strategy,
            "accounts": accounts,
        }


class Strategies(models.Model):
    name = models.TextField(blank=False, null=False)
    dt_from = models.DateTimeField(blank=False, null=False)
    dt_to = models.DateTimeField(blank=True, null=True)
    type = models.IntegerField(choices=StrategiesTypes.choices)
    comment = models.TextField(blank=True, null=True)
    class Meta:
        managed = True
        db_table = 'strategies'


                        
    @staticmethod
    def post_payload(
        name="New strategy", 
        dt_from=None, 
        dt_to=None, 
        type=2, 
        comment="Strategy comment", 
    ):
        return {
            "name": name, 
            "dt_from": timezone.now() if dt_from is None else dt_from, 
            "dt_to": dt_to, 
            "type":type, 
            "comment":comment,
        }

    ## Replaces None for dt_to and sets a very big datetine
    def dt_to_for_comparations(self):
        if self.dt_to is None:
            return timezone.now().replace(hour=23, minute=59)#End of the current day if strategy is not closed
        return self.dt_to
    @staticmethod
    def hurl(request, id):
        return request.build_absolute_uri(reverse('strategies-detail', args=(id, )))

class Accountstransfers(models.Model):
    datetime = models.DateTimeField(blank=False, null=False)
    origin= models.ForeignKey('Accounts', models.CASCADE, blank=False, null=False, related_name="origin")
    destiny= models.ForeignKey('Accounts', models.CASCADE,  blank=False,  null=False, related_name="destiny")
    amount=models.DecimalField(max_digits=100, decimal_places=2, blank=False, null=False, validators=[MinValueValidator(Decimal(0))])
    commission=models.DecimalField(max_digits=100, decimal_places=2, blank=False, null=False, validators=[MinValueValidator(Decimal(0))])
    comment = models.TextField(blank=True, null=False)
    ao_origin = models.ForeignKey("Accountsoperations", models.SET_NULL,  blank=True,  null=True, related_name="ao_origin")
    ao_destiny = models.ForeignKey("Accountsoperations", models.SET_NULL,  blank=True,  null=True, related_name="ao_destiny")
    ao_commission = models.ForeignKey("Accountsoperations", models.SET_NULL,  blank=True,  null=True, related_name="ao_commission")
        
    class Meta:
        managed = True
        db_table = 'accountstransfers'
        
    def __str__(self):
        return functions.string_oneline_object(self)
        
        
    @transaction.atomic
    def save(self, *args, **kwargs):
        self.full_clean() #Used to apply validations

        if self.id is not None: #Update
            Accountsoperations.objects.filter(associated_transfer__id=self.id).delete()
        
        self.ao_origin=Accountsoperations()
        self.ao_origin.datetime=self.datetime
        self.ao_origin.accounts=self.origin
        self.ao_origin.concepts_id=eConcept.TransferOrigin
        self.ao_origin.amount=-self.amount
        self.ao_origin.comment=self.comment
        self.ao_origin.save()
        
        self.ao_destiny=Accountsoperations()
        self.ao_destiny.datetime=self.datetime
        self.ao_destiny.accounts=self.destiny
        self.ao_destiny.concepts_id=eConcept.TransferDestiny
        self.ao_destiny.amount=self.amount
        self.ao_destiny.comment=self.comment
        self.ao_destiny.save()
        
        if self.commission!=0: #Generate always even if amount is 0, delete will be later
            self.ao_commission=Accountsoperations()
            self.ao_commission.datetime=self.datetime
            self.ao_commission.accounts=self.origin
            self.ao_commission.concepts_id=eConcept.BankCommissions
            self.ao_commission.amount=-self.commission
            self.ao_commission.comment=self.comment
            self.ao_commission.save()
        else:
            self.ao_commission = None

        super().save(*args, **kwargs)
        self.ao_origin.associated_transfer=self
        self.ao_origin.save(update_fields=["associated_transfer"])
        self.ao_destiny.associated_transfer=self
        self.ao_destiny.save(update_fields=["associated_transfer"])
        if self.commission!=0:
            self.ao_commission.associated_transfer=self
            self.ao_commission.save(update_fields=["associated_transfer"])

    @transaction.atomic
    def delete(self, *args, **kwargs):
        Accountsoperations.objects.filter(associated_transfer=self.id).delete()
        r=super().delete(*args, **kwargs)
        return r
        
        
    @staticmethod
    def post_payload(datetime=timezone.now(),  origin="http://testserver/api/accounts/4/", destiny="http://testserver/api/accounts/6/", amount=1000, commission=10,  comment="Personal transfer" ):
        return {
            "datetime":datetime, 
            "origin": origin, 
            "destiny":destiny, 
            "amount":amount, 
            "commission":commission, 
            "comment":comment, 
        }

class Profile(models.Model):
    """
    Per-user preferences and configuration.

    `investing_com_curl` stores the cURL parameters (without the leading `curl`
    binary, though a leading `curl` is also tolerated) for the Investing.com
    portfolio CSV export request (e.g. copied from browser DevTools "Copy as cURL"):
    URL (`https://*.investing.com/...`) plus headers (`-H`, `-A`, `-e`, `-b`).
    Parsed and executed safely by `InvestingCom.from_curl()` without `shell=True`.
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    favorites= models.ManyToManyField(Products)
    currency = models.CharField(max_length=4,  blank=False,  null=False, choices=settings.CURRENCIES_CHOICES, default="EUR")
    zone=models.CharField(max_length=50, blank=False, null=False, default="Europe/Madrid")
    investing_com_curl=models.TextField(blank=True, null=True)
    invest_amount_1=models.DecimalField(max_digits=30, decimal_places=6, blank=False, null=False, default=2500)
    invest_amount_2=models.DecimalField(max_digits=30, decimal_places=6, blank=False, null=False, default=3500)
    invest_amount_3=models.DecimalField(max_digits=30, decimal_places=6, blank=False, null=False, default=7800)
    invest_amount_4=models.DecimalField(max_digits=30, decimal_places=6, blank=False, null=False, default=7800)
    invest_amount_5=models.DecimalField(max_digits=30, decimal_places=6, blank=False, null=False, default=7800)
    annual_gains_target=models.DecimalField(max_digits=30, decimal_places=6, blank=False, null=False, default=4)

    class Meta:
        managed = True
        db_table = 'profiles'

class EstimationsDps(models.Model):
    year = models.IntegerField(blank=False, null=False)
    products= models.ForeignKey(Products, models.DO_NOTHING, blank=False, null=False)
    estimation = models.DecimalField(max_digits=30, decimal_places=6, blank=False, null=False)
    date_estimation = models.DateField(blank=False, null=False, default=timezone.now)

    class Meta:
        managed = True
        db_table = 'estimations_dps'
        indexes = [
            models.Index(fields=['products', 'year'], name='estdps_prod_year_idx'),
        ]

    @staticmethod
    def post_payload(year=date.today().year,  products="http://testserver/api/products/79329/",  estimation=0.52,  date_estimation=date.today()):
        return {
            "year":year, 
            "products": products, 
            "estimation": estimation, 
            "date_estimation": date_estimation, 
        }

    @transaction.atomic
    def save(self, *args, **kwargs):
        if self.id is None and EstimationsDps.objects.filter(year=self.year, products=self.products).exists(): 
            old=EstimationsDps.objects.get(year=self.year, products=self.products)
            self.id=old.id #To update it
        models.Model.save(self)

class Dps(models.Model):
    date = models.DateField(blank=False, null=False)
    gross = models.DecimalField(max_digits=18, decimal_places=6, blank=False, null=False)
    products = models.ForeignKey(Products, models.DO_NOTHING, blank=False, null=False)
    paydate = models.DateField(blank=False, null=False)

    class Meta:
        managed = True
        db_table = 'dps'
        indexes = [
            models.Index(fields=['products', 'date'], name='dps_prod_date_idx'),
        ]


class Assets:    
    @staticmethod
    def currencies():
        """
        Returns a list with distinct currencies in accounts
        """
        return list(set(Accounts.currencies()) | set(Investments.currencies()))

    ## This method should take care of diffrent currenciesç
    ## @param month can be None to calculate all year
    def lod_ym_balance_user_by_operationstypes(request, operationstypes_id, year=None,  exclude_dividends=True):
        """
            Returns a list of rows with a structure as in lod_ymv.lod_ymv_transposition
            if year only shows this year, else all database registers
            
            Parameters:
                - request
                - Operationstypes_id,
                - year,
                - exclude_dividends. Boolean. If true excludes in Accountsoperations eConcept.dividends to avoid count them twice in Reports that use Dividends separated
        """
            
        ld=[]
        for currency in Accounts.currencies():
            ao=Accountsoperations.objects.filter(concepts__operationstypes__id=operationstypes_id, accounts__currency=currency)
            if exclude_dividends is True:
                ao=ao.exclude(concepts__id__in=eConcept.dividends())
            
            if year is not None:
                ao=ao.filter(datetime__year=year)
            
            ao=ao.values("datetime__year","datetime__month").annotate(Sum("amount")).order_by("datetime__year", "datetime__month")
            for o in  ao:
                ld.append({"year":o["datetime__year"], "month":o["datetime__month"], "value": Assets.money_convert(casts.dtaware_month_end(o["datetime__year"], o["datetime__month"], request.user.profile.zone), o["amount__sum"], currency, request.user.profile.currency)})

            cc=Creditcardsoperations.objects.filter(concepts__operationstypes__id=operationstypes_id, creditcards__accounts__currency=currency)
            if year is not None:
                cc=cc.filter(datetime__year=year)
            cc=cc.values("datetime__year","datetime__month").annotate(Sum("amount")) 
            for o in  cc:
                ld.append({"year":o["datetime__year"], "month":o["datetime__month"], "value": Assets.money_convert(casts.dtaware_month_end(o["datetime__year"], o["datetime__month"], request.user.profile.zone), o["amount__sum"], currency, request.user.profile.currency)})
        return lod_ymv.lod_ymv_transposition(ld)

    ## This method should take care of diffrent currenciesç
    ## @param month can be None to calculate all year
    def lod_ym_balance_user_by_concepts(request, concepts_ids, year=None):
        """
            Returns a list of rows with a structure as in lod_ymv.lod_ymv_transposition
            if year only shows this year, else all database registers
        """
            
        ld=[]
        for currency in Accounts.currencies():
            ao=Accountsoperations.objects.filter(concepts__id__in=concepts_ids, accounts__currency=currency)
            
            if year is not None:
                ao=ao.filter(datetime__year=year)
            
            ao=ao.values("datetime__year","datetime__month").annotate(Sum("amount")).order_by("datetime__year", "datetime__month")
            for o in  ao:
                ld.append({"year":o["datetime__year"], "month":o["datetime__month"], "value": Assets.money_convert(casts.dtaware_month_end(o["datetime__year"], o["datetime__month"], request.user.profile.zone), o["amount__sum"], currency, request.user.profile.currency)})

            cc=Creditcardsoperations.objects.filter(concepts__id__in=concepts_ids, creditcards__accounts__currency=currency)
            if year is not None:
                cc=cc.filter(datetime__year=year)
            cc=cc.values("datetime__year","datetime__month").annotate(Sum("amount")) 
            for o in  cc:
                ld.append({"year":o["datetime__year"], "month":o["datetime__month"], "value": Assets.money_convert(casts.dtaware_month_end(o["datetime__year"], o["datetime__month"], request.user.profile.zone), o["amount__sum"], currency, request.user.profile.currency)})
        return lod_ymv.lod_ymv_transposition(ld)

    @staticmethod
    def money_convert(dt, amount, from_,  to_):   
        """
            Makes a money conversion from a currency to other in a moment
        """
        pair=CurrencyPair(from_, to_)
        return amount*pair.get_factor(dt)

        
    @staticmethod
    def pl_total_balance(dt, local_currency, mode=ios.IOSModes.sumtotals, request=None):
        """
            Returns a dict with the following keys:
            {'accounts_user': 0, 'investments_user': 0, 'total_user': 0, 'investments_invested_user': 0}
        """
        accounts_user= Accounts.accounts_balance(Accounts.objects.all(), dt, local_currency, request)["balance_user_currency"]
       
        plio=ios.IOS.from_all(dt,  local_currency,  mode, request=request)

        r= { 
            "accounts_user": accounts_user, 
            "investments_user": plio.sum_total_io_current()["balance_user"],
            "total_user": accounts_user+Decimal(plio.sum_total_io_current()["balance_user"]),
            "investments_invested_user": plio.sum_total_io_current()["invested_user"],
            "datetime": dt,
            }
            
        if not mode == ios.IOSModes.sumtotals:
            r["zerorisk_user"]= plio.sum_total_io_current_zerorisk_user()+accounts_user
            
        return r

class FastOperationsCoverage(models.Model):
    datetime = models.DateTimeField(blank=False, null=False)
    investments = models.ForeignKey('Investments', models.DO_NOTHING, blank=False, null=False)
    amount= models.DecimalField(max_digits=30, decimal_places=6, blank=False, null=False)
    comment = models.TextField(blank=True, null=True)

    class Meta:
        managed = True


def list_without_splits(cls):
    queryset = cls.objects.all()
    results = list(queryset.values())
    
    affected_classes = {
        'Quotes': ('products_id', 'datetime', ['quote'], 'div'),
        'Investmentsoperations': ('investments__products_id', 'datetime', ['shares', 'price'], 'op'),
        'Investments': ('products_id', None, ['selling_price'], 'div'),
        'Dividends': ('investments__products_id', 'datetime', ['dps'], 'div'),
        'Orders': ('investments__products_id', 'date', ['shares', 'price'], 'op'),
        'Dps': ('products_id', 'date', ['gross'], 'div'),
        'EstimationsDps': ('products_id', 'date_estimation', ['estimation'], 'div'),
    }
    
    class_name = cls.__name__
    if class_name in affected_classes:
        product_field, date_field, adjust_fields, operation_type = affected_classes[class_name]
        
        from decimal import Decimal
        from moneymoney.models import Splits
        
        splits = list(Splits.objects.all())
        
        for item in results:
            prod_id = None
            if product_field == 'products_id':
                prod_id = item.get('products_id')
            elif product_field == 'investments__products_id':
                inv_id = item.get('investments_id')
                if inv_id:
                    from moneymoney.models import Investments
                    inv = Investments.objects.filter(id=inv_id).select_related('products').first()
                    if inv:
                        prod_id = inv.products_id
                        
            if prod_id is None:
                continue
                
            record_date = None
            if date_field:
                record_date = item.get(date_field)
                
            combined_factor = Decimal('1.0')
            for split in splits:
                if split.products_id == prod_id:
                    is_after = False
                    if record_date is None:
                        is_after = True
                    else:
                        import datetime
                        split_dt = split.datetime
                        if isinstance(record_date, datetime.datetime):
                            if timezone.is_aware(record_date):
                                if not timezone.is_aware(split_dt):
                                    split_dt = timezone.make_aware(split_dt)
                            else:
                                if timezone.is_aware(split_dt):
                                    split_dt = timezone.make_naive(split_dt)
                            is_after = record_date < split_dt
                        elif isinstance(record_date, datetime.date):
                            is_after = record_date < split_dt.date()
                            
                    if is_after:
                        factor = Decimal(split.after) / Decimal(split.before)
                        combined_factor *= factor
                        
            if combined_factor != Decimal('1.0'):
                for field in adjust_fields:
                    if item.get(field) is not None:
                        val = Decimal(str(item[field]))
                        if operation_type == 'div':
                            item[field] = val * combined_factor
                        elif operation_type == 'op':
                            if field == 'shares':
                                item[field] = val / combined_factor
                            elif field == 'price':
                                item[field] = val * combined_factor
                                
    return results

for name, obj in list(globals().items()):
    if isinstance(obj, type) and issubclass(obj, models.Model) and obj is not models.Model:
        setattr(obj, 'list_without_splits', classmethod(list_without_splits))
        
