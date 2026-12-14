# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class VehiculoDocumentoTipo(models.Model):
    """Catálogo configurable de tipos de documentos y revisiones vehiculares."""
    _name = 'gestion.vehiculo.doc.tipo'
    _description = 'Tipo de Documento Vehicular'
    _order = 'sequence asc, name asc'

    name = fields.Char(string='Nombre del Documento', required=True)
    code = fields.Char(string='Código Corto', required=True)
    sequence = fields.Integer(string='Orden', default=10)
    alert_days = fields.Integer(
        string='Días de Alerta',
        default=20,
        help='Cantidad de días antes del vencimiento para mostrar alerta amarilla.',
    )
    required_for_fuec = fields.Boolean(
        string='Exigido para FUEC',
        default=True,
        help='Si está activo, el módulo FUEC revisará este documento antes de emitir.',
    )
    is_default = fields.Boolean(
        string='Cargar por Defecto',
        default=True,
        help='Se agrega automáticamente al pulsar "Cargar documentos estándar".',
    )
    active = fields.Boolean(string='Activo', default=True)

    @api.constrains('code')
    def _check_unique_code(self):
        for rec in self:
            if not rec.code:
                continue
            duplicate = self.search([
                ('code', '=', rec.code),
                ('id', '!=', rec.id),
            ], limit=1)
            if duplicate:
                raise ValidationError(
                    _('Ya existe un tipo de documento con el código "%s".') % rec.code
                )


class VehiculoEntidad(models.Model):
    """Catálogo de aseguradoras, CDAs y empresas emisoras de revisiones."""
    _name = 'gestion.vehiculo.entidad'
    _description = 'Entidad Emisora (Aseguradora / CDA)'
    _order = 'name asc'

    name = fields.Char(string='Nombre de Entidad', required=True)
    entity_type = fields.Selection(
        selection=[
            ('aseguradora', 'Aseguradora'),
            ('cda', 'CDA / Centro de Diagnóstico'),
            ('taller', 'Taller / Revisión Bimestral'),
            ('otro', 'Otra Entidad'),
        ],
        string='Tipo de Entidad',
        default='aseguradora',
        required=True,
    )
    active = fields.Boolean(string='Activo', default=True)


class VehiculoBanco(models.Model):
    """Catálogo de bancos para datos de pago de propietarios."""
    _name = 'gestion.vehiculo.banco'
    _description = 'Banco de Propietario'
    _order = 'name asc'

    name = fields.Char(string='Nombre del Banco', required=True)
    code = fields.Char(string='Código')
    active = fields.Boolean(string='Activo', default=True)


class VehiculoCarroceria(models.Model):
    """Catálogo de tipos de carrocería."""
    _name = 'gestion.vehiculo.carroceria'
    _description = 'Carrocería de Vehículo'
    _order = 'name asc'

    name = fields.Char(string='Carrocería', required=True)
    active = fields.Boolean(string='Activo', default=True)


class VehiculoClase(models.Model):
    """Catálogo de clases de vehículo."""
    _name = 'gestion.vehiculo.clase'
    _description = 'Clase de Vehículo'
    _order = 'name asc'

    name = fields.Char(string='Clase de Vehículo', required=True)
    active = fields.Boolean(string='Activo', default=True)


class VehiculoCabina(models.Model):
    """Catálogo de tipos de cabina."""
    _name = 'gestion.vehiculo.cabina'
    _description = 'Tipo de Cabina'
    _order = 'name asc'

    name = fields.Char(string='Tipo de Cabina', required=True)
    active = fields.Boolean(string='Activo', default=True)


class VehiculoCarpa(models.Model):
    """Catálogo de tipos de carpa."""
    _name = 'gestion.vehiculo.carpa'
    _description = 'Tipo de Carpa'
    _order = 'name asc'

    name = fields.Char(string='Tipo de Carpa', required=True)
    active = fields.Boolean(string='Activo', default=True)


class VehiculoTraccion(models.Model):
    """Catálogo de tipos de tracción del vehículo."""
    _name = 'gestion.vehiculo.traccion'
    _description = 'Tracción del Vehículo'
    _order = 'name asc'

    name = fields.Char(string='Tracción', required=True)
    active = fields.Boolean(string='Activo', default=True)
