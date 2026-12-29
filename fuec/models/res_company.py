# -*- coding: utf-8 -*-
from odoo import fields, models

# Textos por defecto editables desde Ajustes -> FUEC
DEFAULT_SAFETY_RECOMMENDATIONS = (
    'Use permanentemente el cinturón de seguridad, permanezca sentado mientras el vehículo esté en movimiento, '
    'no distraiga al conductor, identifique las salidas de emergencia y conserve la calma ante cualquier eventualidad.'
)
DEFAULT_EMERGENCY_LINES = (
    'Emergencias Nacional: 123 | Policía de Carreteras: #767 | SuperTransporte: 01 8000 915 615'
)


class ResCompany(models.Model):
    """Agrega imágenes institucionales (banner único o logos individuales), firma digital, seguridad y copia automática."""
    _inherit = 'res.company'

    fuec_gov_logos_banner = fields.Image(
        string='Banner Logos Institucionales (Imagen Única)',
        max_width=1600,
        max_height=400,
        help='Imagen única horizontal con los 3 logos (Colombia Potencia de la Vida, MinTransporte y SuperTransporte) '
             'que se imprime centrada al lado del logo de la empresa en el PDF del FUEC.',
    )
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

    # Seguridad a ocupantes y líneas de emergencia (Art. 11 Res. 315/2013)
    fuec_safety_recommendations = fields.Text(
        string='Recomendaciones de Seguridad para Ocupantes',
        default=DEFAULT_SAFETY_RECOMMENDATIONS,
        help='Texto de seguridad vial y protocolo de emergencia que se imprime en el PDF y Portal QR del FUEC.',
    )
    fuec_emergency_lines = fields.Char(
        string='Líneas de Emergencia y Atención',
        default=DEFAULT_EMERGENCY_LINES,
        help='Números de emergencia (ej. 123, #767, línea de la empresa) visibles en el PDF y Portal QR.',
    )
    fuec_auto_send_owner_copy = fields.Boolean(
        string='Enviar Copia Automática al Propietario al Activar FUEC',
        default=True,
        help='Si está activo, al pulsar Activar en un FUEC se envía automáticamente copia PDF al correo del propietario del vehículo.',
    )
