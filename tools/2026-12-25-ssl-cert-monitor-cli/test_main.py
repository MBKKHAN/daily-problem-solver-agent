"""
Tests for SSL Certificate Expiry & Cipher Auditor CLI
"""

import pytest
from unittest.mock import patch, MagicMock
from main import check_endpoint


@patch('socket.create_connection')
@patch('ssl.create_default_context')
def test_check_endpoint_success(mock_create_context, mock_create_connection):
    mock_ssock = MagicMock()
    mock_ssock.cipher.return_value = ("ECDHE-RSA-AES128-GCM-SHA256", "TLSv1.2", 128)
    mock_ssock.version.return_value = "TLSv1.3"
    
    # Mock certificate expiry 50 days in future
    from datetime import datetime, timezone, timedelta
    future_date = datetime.now(timezone.utc) + timedelta(days=50)
    not_after_str = future_date.strftime('%b %d %H:%M:%S %Y GMT')
    
    mock_ssock.getpeercert.return_value = {
        "notAfter": not_after_str,
        "issuer": [[("commonName", "Test CA")]],
        "subject": [[("commonName", "example.com")]]
    }
    
    mock_context = MagicMock()
    mock_context.wrap_socket.return_value.__enter__.return_value = mock_ssock
    mock_create_context.return_value = mock_context

    result = check_endpoint("example.com", 443)
    assert result["status"] == "success"
    assert result["host"] == "example.com"
    assert result["days_remaining"] >= 49
    assert result["issuer"] == "Test CA"
    assert result["version"] == "TLSv1.3"


@patch('socket.create_connection')
def test_check_endpoint_failure(mock_create_connection):
    mock_create_connection.side_effect = Exception("Connection refused")
    result = check_endpoint("bad-host.com", 443)
    assert result["status"] == "error"
    assert "Connection refused" in result["error_message"]
