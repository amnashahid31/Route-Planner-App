from rest_framework import serializers


class RouteResponseSerializer(serializers.Serializer):
    route_coordinates = serializers.ListField(child=serializers.ListField(child=serializers.FloatField()))
    fuel_stops = serializers.ListField(child=serializers.DictField())
    total_cost = serializers.DecimalField(max_digits=10, decimal_places=4)
    total_distance = serializers.FloatField()
    map_url = serializers.CharField()


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=255, required=False)
    end = serializers.CharField(max_length=255, required=False)
    start_location = serializers.CharField(max_length=255, required=False)
    finish_location = serializers.CharField(max_length=255, required=False)

    def validate(self, attrs):
        start = attrs.get('start') or attrs.get('start_location')
        end = attrs.get('end') or attrs.get('finish_location')

        if not start or not end:
            raise serializers.ValidationError('Both start and end locations are required.')

        attrs['start'] = start
        attrs['end'] = end
        return attrs