# -*- coding: utf-8 -*-
from odoo import models, _
from odoo.exceptions import ValidationError


class FuecPreoperacionalBlock(models.Model):
    """Bloquea la emisión o activación de FUEC cuando el último preoperacional del vehículo está en No Apto."""
    _inherit = 'fuec.fuec'

    def _get_expediente_for_preop_check(self):
        """Obtiene el Expediente Vehicular asociado al FUEC."""
        self.ensure_one()
        if self.expediente_id:
            return self.expediente_id
        if self.vehicle_id:
            return self.env['gestion.vehiculo'].sudo().search(
                [('vehicle_id', '=', self.vehicle_id.id)],
                limit=1,
            )
        return self.env['gestion.vehiculo']

    def _collect_all_alerts(self, expediente):
        """Agrega la alerta visual de Preoperacional No Apto en el banner superior del formulario FUEC."""
        alerts = list(super()._collect_all_alerts(expediente))
        if expediente and hasattr(expediente, 'check_preoperacional_fuec_block'):
            is_blocked, _msg = expediente.check_preoperacional_fuec_block()
            if is_blocked:
                last_preop = expediente.last_preoperacional_id
                ref = last_preop.name if last_preop else _('Último preoperacional')
                alerts.insert(
                    0,
                    _('PREOPERACIONAL NO APTO (%s): Existen fallas críticas pendientes por resolver.') % ref,
                )
        return alerts

    def _validate_vehicle_and_documents(self):
        """Impide guardar (en borrador o activo) o activar un FUEC si el último preoperacional bloquea operación."""
        super()._validate_vehicle_and_documents()
        for rec in self:
            if not rec.vehicle_id or rec.state in ('expired', 'cancelled'):
                continue
            expediente = rec._get_expediente_for_preop_check()
            if expediente and hasattr(expediente, 'check_preoperacional_fuec_block'):
                is_blocked, block_msg = expediente.check_preoperacional_fuec_block()
                if is_blocked:
                    raise ValidationError(block_msg)
