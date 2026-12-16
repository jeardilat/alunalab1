# -*- coding: utf-8 -*-
import base64
import json
import logging

from odoo import Command, http, _
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

_logger = logging.getLogger(__name__)

# Parámetro ajustable: límite máximo por fotografía adjunta desde el celular (5 MB)
MAX_PHOTO_BYTES = 5 * 1024 * 1024

CATEGORY_LABELS = {
    '1_documentacion': '1. Documentación',
    '2_externo_interno': '2. Estado Externo e Interno',
    '3_niveles_mecanica': '3. Niveles y Mecánica',
    '4_conductor': '4. Estado del Conductor',
}


class PreoperacionalPortalController(http.Controller):
    """Formulario Web Móvil público para diligenciar el preoperacional desde celular o QR por placa."""

    def _get_grouped_items(self):
        """Agrupa los ítems activos del catálogo en las 4 secciones del formulario móvil."""
        items = request.env['gestion.preoperacional.item'].sudo().search([('active', '=', True)])
        groups = []
        for cat_key, cat_label in CATEGORY_LABELS.items():
            cat_items = items.filtered(lambda i: i.category == cat_key)
            if cat_items:
                groups.append({
                    'key': cat_key,
                    'label': cat_label,
                    'items': cat_items,
                })
        return groups

    @http.route(['/preoperacional', '/preoperacional/<string:placa>'], type='http', auth='public', website=False, csrf=True)
    def preoperacional_form(self, placa=None, **kwargs):
        """Renderiza el formulario web móvil, prellenando la placa si viene desde el QR del vehículo."""
        Preop = request.env['gestion.preoperacional'].sudo()
        clean_plate = Preop._normalize_plate(placa) if placa else ''
        expediente = Preop.find_active_expediente_by_plate(clean_plate) if clean_plate else False

        active_plates = request.env['gestion.vehiculo'].sudo().search(
            [('state', '=', 'activo')],
            order='license_plate asc',
        ).mapped('license_plate')
        active_plates = [p for p in active_plates if p]

        values = {
            'prefill_plate': expediente.license_plate if expediente else clean_plate,
            'prefill_expediente': expediente,
            'active_plates': active_plates,
            'item_groups': self._get_grouped_items(),
            'csrf_token': request.csrf_token(),
            'error_message': kwargs.get('error', ''),
        }
        return request.render('gestion_operativa.preoperacional_mobile_form', values)

    @http.route('/preoperacional/api/validate', type='http', auth='public', methods=['POST'], website=False, csrf=False)
    def preoperacional_validate_api(self, **kwargs):
        """Valida en vivo la Placa y la Cédula del conductor, devolviendo odómetro anterior y alertas documentales."""
        try:
            payload = json.loads(request.httprequest.data.decode('utf-8') or '{}')
        except Exception:
            payload = kwargs

        Preop = request.env['gestion.preoperacional'].sudo()
        expediente = Preop.find_active_expediente_by_plate(payload.get('placa', ''))
        contacto = Preop.find_active_contacto_by_vat(payload.get('cedula', ''))

        response = {
            'vehicle_ok': bool(expediente),
            'vehicle_plate': expediente.license_plate if expediente else '',
            'vehicle_project': expediente.contrato_id.name if expediente and expediente.contrato_id else 'Sin contrato',
            'vehicle_supervisor': expediente.supervisor_id.name if expediente and expediente.supervisor_id else 'Sin supervisor',
            'last_odometer': int(expediente.vehicle_id.odometer or 0) if expediente and expediente.vehicle_id else 0,
            'driver_ok': bool(contacto),
            'driver_name': contacto.name if contacto else '',
            'driver_role': dict(contacto._fields['role_type'].selection).get(contacto.role_type, '') if contacto else '',
            'doc_alerts': Preop.get_live_document_alerts(expediente, contacto) if expediente else [],
        }
        return request.make_json_response(response)

    @http.route('/preoperacional/submit', type='http', auth='public', methods=['POST'], website=False, csrf=True)
    def preoperacional_submit(self, **post):
        """Procesa el envío del formulario móvil (respuestas, fotos de novedades y firma táctil)."""
        Preop = request.env['gestion.preoperacional'].sudo()
        plate_input = (post.get('placa') or '').strip()
        vat_input = (post.get('cedula') or '').strip()
        km_raw = (post.get('kilometraje') or '0').strip()

        try:
            expediente = Preop.find_active_expediente_by_plate(plate_input)
            if not expediente:
                return self.preoperacional_form(
                    placa=plate_input,
                    error=_('No se encontró un vehículo ACTIVO con la placa "%s". Verifica la placa e intenta de nuevo.') % plate_input,
                )

            contacto = Preop.find_active_contacto_by_vat(vat_input)
            if not contacto:
                return self.preoperacional_form(
                    placa=expediente.license_plate,
                    error=_('No se encontró un conductor ACTIVO con la cédula "%s" en Gestión Contactos.') % vat_input,
                )

            try:
                kilometraje = float(km_raw)
            except ValueError:
                return self.preoperacional_form(
                    placa=expediente.license_plate,
                    error=_('El kilometraje ingresado no es un número válido.'),
                )

            last_odo = expediente.vehicle_id.odometer or 0.0
            if kilometraje < last_odo:
                return self.preoperacional_form(
                    placa=expediente.license_plate,
                    error=_('El kilometraje (%s km) no puede ser menor al último registrado (%s km).') % (
                        int(kilometraje), int(last_odo)
                    ),
                )

            signature_b64 = False
            sig_data = (post.get('driver_signature') or '').strip()
            if sig_data and ',' in sig_data:
                signature_b64 = sig_data.split(',', 1)[1]

            active_items = request.env['gestion.preoperacional.item'].sudo().search([('active', '=', True)])
            line_commands = []
            uploaded_files = request.httprequest.files

            for item in active_items:
                ans = post.get(f'item_{item.id}', 'cumple')
                if ans not in ('cumple', 'no_cumple', 'na'):
                    ans = 'cumple'
                note = (post.get(f'note_{item.id}') or '').strip()

                photo_b64 = False
                photo_name = False
                file_storage = uploaded_files.get(f'photo_{item.id}')
                if file_storage and file_storage.filename:
                    raw_bytes = file_storage.read(MAX_PHOTO_BYTES + 1)
                    if len(raw_bytes) <= MAX_PHOTO_BYTES and raw_bytes:
                        photo_b64 = base64.b64encode(raw_bytes)
                        photo_name = file_storage.filename

                line_commands.append(Command.create({
                    'item_id': item.id,
                    'answer': ans,
                    'notes': note or False,
                    'evidence_photo': photo_b64,
                    'evidence_filename': photo_name,
                }))

            record = Preop.create({
                'expediente_id': expediente.id,
                'placa_ingresada': expediente.license_plate,
                'driver_vat_input': vat_input,
                'contacto_id': contacto.id,
                'kilometraje': kilometraje,
                'previous_odometer': last_odo,
                'origin': 'web',
                'observations': (post.get('observations') or '').strip() or False,
                'driver_signature': signature_b64,
                'linea_ids': line_commands,
            })

            return request.render('gestion_operativa.preoperacional_mobile_success', {
                'preop': record,
            })

        except (ValidationError, UserError) as err:
            request.env.cr.rollback()
            return self.preoperacional_form(
                placa=plate_input,
                error=str(err),
            )
        except Exception as exc:
            request.env.cr.rollback()
            _logger.exception('Error inesperado al registrar preoperacional web para placa %s', plate_input)
            return self.preoperacional_form(
                placa=plate_input,
                error=_('Ocurrió un error interno al guardar el registro (%s). Por favor intenta de nuevo.') % str(exc),
            )
