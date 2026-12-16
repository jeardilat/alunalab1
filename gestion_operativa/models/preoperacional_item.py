# -*- coding: utf-8 -*-
from odoo import fields, models


class GestionPreoperacionalItem(models.Model):
    """Catálogo configurable de preguntas del checklist preoperacional."""
    _name = 'gestion.preoperacional.item'
    _description = 'Ítem de Inspección Preoperacional'
    _order = 'category asc, sequence asc, id asc'

    sequence = fields.Integer(string='Orden', default=10)
    code = fields.Char(string='Código', required=True)
    name = fields.Char(string='Pregunta / Ítem a Verificar', required=True)
    category = fields.Selection(
        selection=[
            ('1_documentacion', '1. Documentación'),
            ('2_externo_interno', '2. Estado Externo e Interno'),
            ('3_niveles_mecanica', '3. Niveles y Mecánica'),
            ('4_conductor', '4. Estado del Conductor'),
        ],
        string='Grupo',
        required=True,
        default='2_externo_interno',
    )
    is_critical = fields.Boolean(
        string='Ítem Crítico (Bloquea Operación / FUEC)',
        default=False,
        help='Si el conductor marca "No Cumple" en este ítem, el preoperacional queda en estado No Apto y bloquea la generación de FUEC hasta que el supervisor lo resuelva.',
    )
    allow_na = fields.Boolean(
        string='Permite N/A',
        default=True,
        help='Permite seleccionar "No Aplica" en el formulario móvil.',
    )
    active = fields.Boolean(string='Activo', default=True)
