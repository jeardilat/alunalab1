# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    """Agrega las imágenes institucionales y la firma digital usadas en el PDF del FUEC."""
    _inherit = 'res.company'

    fuec_logo_gobierno = fields.Image(
        string='Logo Gobierno (Colombia Potencia de la Vida)',
        max_width=600,
        max_height=250,
    )
    fuec_logo_mintransporte = fields.Image(
        string='Logo Ministerio de Transporte',
        max_width=600,
        max_height=250,
    )
    fuec_logo_supertransporte = fields.Image(
        string='Logo Vigilado SuperTransporte',
        max_width=600,
        max_height=250,
    )
    fuec_legal_signature = fields.Image(
        string='Firma Representante Legal (FUEC)',
        max_width=600,
        max_height=250,
    )
