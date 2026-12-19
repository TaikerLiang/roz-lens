from fastapi import APIRouter, Depends, HTTPException

from app.auth import User, current_user
from app.db import Session, get_session
from app.models import Invoice

router = APIRouter()


def load_invoice(db: Session, invoice_id: int) -> Invoice:
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


@router.get("/invoices/{invoice_id}")
def read_invoice(invoice_id: int, user: User = Depends(current_user), db: Session = Depends(get_session)):
    return load_invoice(db, invoice_id).to_dict()


@router.delete("/invoices/{invoice_id}")
def delete_invoice(invoice_id: int, user: User = Depends(current_user), db: Session = Depends(get_session)):
    invoice = load_invoice(db, invoice_id)
    if invoice.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Invoice not found")
    db.delete(invoice)
    db.commit()
