from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from .models import EventType
from .serializers import EventTypeSerializer


class EventTypeListView(generics.ListAPIView):
    queryset = EventType.objects.all()
    serializer_class = EventTypeSerializer
    permission_classes = [IsAuthenticated]