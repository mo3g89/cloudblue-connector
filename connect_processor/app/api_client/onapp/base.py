import json
import requests
import logging

LOG = logging.getLogger("Connector_main")


class OnAppClientRequestError(Exception):
    """Raised when OnApp api http response is not ok"""
    pass


class OnAppClientAuthError(Exception):
    """Raised when OnApp api http response with authentication error"""
    pass


class OnAppClientUnprocessableEntityError(Exception):
    """Raised when OnApp api http response exist error"""
    pass


class OnAppClientNotFoundError(Exception):
    """Raised when OnApp api http response not found error"""
    pass


class OnAppPasswordValidationError(Exception):
    """Raised when OnApp api http response return password validation error"""
    pass


class OnAppRequests(object):
    url = str
    login = str
    token = str
    HTTP_RESPONSE_OK = 200
    HTTP_RESPONSE_SCHEDULED = 201
    HTTP_RESPONSE_NO_CONTENT = 204
    HTTP_RESPONSE_UNAUTHORIZED = 401
    HTTP_RESPONSE_FORBIDDEN = 403
    HTTP_RESPONSE_NOT_FOUND = 404
    HTTP_RESPONSE_UNPROCESSABLE_ENTITY = 422
    HTTP_RESPONSE_INTERNAL_SERVER_ERROR = 500
    HTTP_RESPONSE_SERVICE_UNAVAILABLE = 503

    def _send_request(self, end_point, rtype='get', payload=None, get_args=''):
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        url = '{}/{}.json{}'.format(self.url, end_point, get_args)
        LOG.debug('Request URL: {}\nPayload: {}'.format(url, str(payload)))
        #print(('Request URL: {}\nPayload: {}'.format(url, str(payload))))

        send_request = requests.get
        if rtype == 'post':
            send_request = requests.post
        elif rtype == 'put':
            send_request = requests.put
        elif rtype == 'delete':
            send_request = requests.delete

        if payload:
            resp = send_request(url, auth=(self.login, self.token), data=json.dumps(payload),
                                headers=headers, verify=False)
        else:
            resp = send_request(url, auth=(self.login, self.token), headers=headers, verify=False)

        LOG.debug('Resp Code: {}\nResp: Content: {}'.format(resp.status_code, resp.text))

        return self._verified_resp(resp)

    def _verified_resp(self, response):
        if response.status_code == self.HTTP_RESPONSE_NO_CONTENT:
            return response
        elif response.status_code == self.HTTP_RESPONSE_UNAUTHORIZED:
            raise OnAppClientAuthError("Auth error, received response code 401")
        elif response.status_code == self.HTTP_RESPONSE_UNPROCESSABLE_ENTITY:
            raise OnAppClientUnprocessableEntityError(response.text)
        elif response.status_code == self.HTTP_RESPONSE_NOT_FOUND:
            raise OnAppClientNotFoundError(response.text)
        elif not response.ok:
            raise OnAppClientRequestError("Api server internal error, http status code:{}".format(response.status_code))
        try:
            response.json()
        except Exception:
            raise OnAppClientRequestError(
                "Api server response is not a valid json\n Response text:\n{}".format(response.text))

        return response

    @staticmethod
    def _find_values(key, json_repr):
        results = []

        def _decode_dict(a_dict):
            try:
                results.append(a_dict[key])
            except KeyError:
                pass
            return a_dict

        json.loads(json_repr, object_hook=_decode_dict)  # Return value ignored.
        return results

    def _get(self, end_point, get_args=''):
        return self._send_request(end_point=end_point, rtype='get', get_args=get_args)

    def _add(self, end_point, payload=None):
        return self._send_request(end_point=end_point, payload=payload, rtype='post')

    def _update(self, end_point, payload):
        return self._send_request(end_point=end_point, payload=payload, rtype='put')

    def _delete(self, end_point, payload=None):
        return self._send_request(end_point=end_point, rtype='delete', payload=payload)
