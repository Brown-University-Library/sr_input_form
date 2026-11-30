# -*- coding: utf-8 -*-

import json, logging, uuid

from django.contrib.auth.models import User
from django.db import models
log = logging.getLogger(__name__)


class UserProfile( models.Model ):
    """
    - from <https://simpleisbetterthancomplex.com/tutorial/2016/07/22/how-to-extend-django-user-model.html#onetoone>
    - reminder: if I know I'll need to access UserProfile entries...
      `users = User.objects.all().select_related('profile')`
      ...to minimize extra db queries.
    """
    user = models.OneToOneField( User, on_delete=models.SET_NULL, related_name='profile', null=True, blank=True )  # null=True so I can pre-create the user-profile entries if desired
    uu_id = models.UUIDField( default=uuid.uuid4, editable=False )
    email = models.EmailField( default='', blank=True )
    old_db_id = models.IntegerField( null=True, blank=True )
    can_delete_doc = models.BooleanField( default=False )
    last_logged_in = models.DateTimeField( null=True, blank=True )

    class Meta:
        managed = True

class MarkedForDeletion( models.Model ):
    """ Indicates main DB records marked for deletion, and, eventually, saves jsonized document-data. """
    id = models.UUIDField( primary_key=True, default=uuid.uuid4, editable=False )
    old_db_id = models.IntegerField()
    doc_uu_id = models.UUIDField( default=uuid.uuid4, editable=True )
    doc_json_data = models.TextField( default="{}" )
    patron_json_data = models.TextField( default="{}" )
    create_date = models.DateTimeField( auto_now_add=True )

    def save(self, *args, **kwargs):
        try:
            json.loads( self.doc_json_data )
        except:
            message = 'problem saving entered doc_json_data'
            log.exception( f'{message}; traceback follows; processing will halt' )
            raise Exception( message )
        try:
            json.loads( self.patron_json_data )
        except:
            message = 'problem saving entered patron_json_data'
            log.exception( f'{message}; traceback follows; processing will halt' )
            raise Exception( message )
        super( MarkedForDeletion, self ).save()

    class Meta:
        managed = True
